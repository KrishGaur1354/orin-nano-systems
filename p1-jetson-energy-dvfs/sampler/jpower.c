// SPDX-License-Identifier: MIT
/*
 * jpower: power-rail and clock sampler for NVIDIA Jetson (Orin Nano and friends).
 *
 * Reads the INA3221 rail monitors that the kernel exposes through hwmon, plus
 * CPU cpufreq and GPU devfreq clocks, at a fixed rate. It can run a command
 * and report the energy that command used, optionally minus an idle baseline.
 *
 *   jpower --list
 *   jpower -i 5 -o run.csv -s run.json --idle 5 -- trtexec --loadEngine=m.engine
 *   jpower -d 10 -o idle.csv
 *
 * Timestamps are CLOCK_MONOTONIC seconds, the same clock as Python's
 * time.monotonic(), so markers written by the workload line up with samples.
 *
 * Set JPOWER_SYSFS_ROOT to point at a fake sysfs tree for testing off-board.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <ctype.h>
#include <math.h>
#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define MAX_RAILS 16
#define MAX_CLKS 16
#define PATH_LEN 512

struct rail {
	char name[64];
	int fd_mv;      /* bus voltage, mV */
	int fd_ma;      /* current, mA */
	double energy_j;
	double idle_mw;
	double last_mw;
	int have_last;
	long invalid;
};

struct clk {
	char name[64];
	int fd;
};

static struct rail rails[MAX_RAILS];
static int nrails;
static struct clk clks[MAX_CLKS];
static int nclks;
static const char *root = "";
static volatile sig_atomic_t stop_flag;

static void on_signal(int sig) { (void)sig; stop_flag = 1; }

static double now_s(void)
{
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (double)ts.tv_sec + ts.tv_nsec / 1e9;
}

static void rootpath(char *out, size_t n, const char *fmt, const char *a, const char *b)
{
	char tmp[PATH_LEN];
	snprintf(tmp, sizeof(tmp), fmt, a, b);
	snprintf(out, n, "%s%s", root, tmp);
}

static int read_line(const char *path, char *buf, size_t n)
{
	FILE *f = fopen(path, "r");
	if (!f)
		return -1;
	if (!fgets(buf, (int)n, f)) {
		fclose(f);
		return -1;
	}
	fclose(f);
	buf[strcspn(buf, "\n")] = 0;
	return 0;
}

/* Re-read a sysfs attribute through a kept-open fd. Returns -1 on error. */
static long read_fd_long(int fd)
{
	char buf[64];
	ssize_t r = pread(fd, buf, sizeof(buf) - 1, 0);
	if (r <= 0 || (size_t)r == sizeof(buf) - 1)
		return -1;
	buf[r] = 0;
	char *end;
	errno = 0;
	long value = strtol(buf, &end, 10);
	if (errno || end == buf)
		return -1;
	while (isspace((unsigned char)*end)) end++;
	return *end ? -1 : value;
}

static void discover_rails(void)
{
	char dir[PATH_LEN], path[PATH_LEN], name[64];
	DIR *d;
	struct dirent *e;

	rootpath(dir, sizeof(dir), "%s%s", "/sys/class/hwmon", "");
	d = opendir(dir);
	if (!d)
		return;
	while ((e = readdir(d)) && nrails < MAX_RAILS) {
		if (strncmp(e->d_name, "hwmon", 5))
			continue;
		snprintf(path, sizeof(path), "%s/%s/name", dir, e->d_name);
		if (read_line(path, name, sizeof(name)) || strncmp(name, "ina3221", 7))
			continue;
		/* ina3221: in1..in3 are bus voltages, curr1..curr3 the currents. */
		for (int ch = 1; ch <= 3 && nrails < MAX_RAILS; ch++) {
			struct rail *r = &rails[nrails];
			char label[64] = "";
			snprintf(path, sizeof(path), "%s/%s/in%d_label", dir, e->d_name, ch);
			if (read_line(path, label, sizeof(label)) || !label[0])
				snprintf(label, sizeof(label), "%s_ch%d", e->d_name, ch);
			if (strstr(label, "NC"))  /* unconnected channel */
				continue;
			snprintf(path, sizeof(path), "%s/%s/in%d_input", dir, e->d_name, ch);
			r->fd_mv = open(path, O_RDONLY | O_CLOEXEC);
			snprintf(path, sizeof(path), "%s/%s/curr%d_input", dir, e->d_name, ch);
			r->fd_ma = open(path, O_RDONLY | O_CLOEXEC);
			if (r->fd_mv < 0 || r->fd_ma < 0) {
				if (r->fd_mv >= 0) close(r->fd_mv);
				if (r->fd_ma >= 0) close(r->fd_ma);
				continue;
			}
			snprintf(r->name, sizeof(r->name), "%s", label);
			nrails++;
		}
	}
	closedir(d);
}

static void add_clk(const char *name, const char *path)
{
	if (nclks >= MAX_CLKS)
		return;
	int fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd < 0)
		return;
	snprintf(clks[nclks].name, sizeof(clks[nclks].name), "%s", name);
	clks[nclks].fd = fd;
	nclks++;
}

static int cmp_str(const void *a, const void *b)
{
	return strcmp(*(char *const *)a, *(char *const *)b);
}

static void discover_clocks(void)
{
	char dir[PATH_LEN], path[PATH_LEN], name[96];
	char *names[64];
	int n = 0;
	DIR *d;
	struct dirent *e;

	/* CPU: one entry per cpufreq policy (Orin Nano has one per cluster). */
	rootpath(dir, sizeof(dir), "%s%s", "/sys/devices/system/cpu/cpufreq", "");
	d = opendir(dir);
	if (d) {
		while ((e = readdir(d)) && n < 64)
			if (!strncmp(e->d_name, "policy", 6))
				names[n++] = strdup(e->d_name);
		closedir(d);
		qsort(names, n, sizeof(char *), cmp_str);
		for (int i = 0; i < n; i++) {
			snprintf(path, sizeof(path), "%s/%s/scaling_cur_freq", dir, names[i]);
			snprintf(name, sizeof(name), "cpu_%s_khz", names[i]);
			add_clk(name, path);
			free(names[i]);
		}
	}

	/* GPU: devfreq device whose name mentions gpu (e.g. 17000000.gpu). */
	rootpath(dir, sizeof(dir), "%s%s", "/sys/class/devfreq", "");
	d = opendir(dir);
	if (d) {
		while ((e = readdir(d))) {
			if (e->d_name[0] == '.' || !strstr(e->d_name, "gpu"))
				continue;
			snprintf(path, sizeof(path), "%s/%s/cur_freq", dir, e->d_name);
			snprintf(name, sizeof(name), "gpu_%s_hz", e->d_name);
			add_clk(name, path);
		}
		closedir(d);
	}

	/* GPU busy counter, 0..1000. */
	rootpath(path, sizeof(path), "%s%s", "/sys/devices/platform/17000000.gpu/load", "");
	add_clk("gpu_load_permille", path);

	/* EMC (memory) rate lives in debugfs, so it only shows up when run as root. */
	static const char *const emc_paths[] = {
		"/sys/kernel/debug/bpmp/debug/clk/emc/rate",
		"/sys/kernel/debug/clk/emc/clk_rate",
	};
	for (size_t i = 0; i < sizeof(emc_paths) / sizeof(emc_paths[0]); i++) {
		int before = nclks;
		rootpath(path, sizeof(path), "%s%s", emc_paths[i], "");
		add_clk("emc_hz", path);
		if (nclks > before)
			break;
	}
}

static void list_sensors(void)
{
	printf("rails (%d):\n", nrails);
	for (int i = 0; i < nrails; i++)
		printf("  %-20s %ld mV  %ld mA\n", rails[i].name,
		       read_fd_long(rails[i].fd_mv), read_fd_long(rails[i].fd_ma));
	printf("clocks (%d):\n", nclks);
	for (int i = 0; i < nclks; i++)
		printf("  %-28s %ld\n", clks[i].name, read_fd_long(clks[i].fd));
}

static void csv_header(FILE *f)
{
	fprintf(f, "t_mono_s");
	for (int i = 0; i < nrails; i++)
		fprintf(f, ",%s_mV,%s_mA,%s_mW", rails[i].name, rails[i].name, rails[i].name);
	for (int i = 0; i < nclks; i++)
		fprintf(f, ",%s", clks[i].name);
	fprintf(f, "\n");
}

/* One sample: read every sensor, integrate energy (trapezoid), log a CSV row. */
static void sample(FILE *csv, double t, double dt, int integrate)
{
	if (csv)
		fprintf(csv, "%.6f", t);
	for (int i = 0; i < nrails; i++) {
		struct rail *r = &rails[i];
		long mv = read_fd_long(r->fd_mv), ma = read_fd_long(r->fd_ma);
		/* These rails are unidirectional. A bad read breaks the trapezoid.
		 * Never replace it with a fabricated zero or integrate across a gap. */
		if (mv < 0 || ma < 0) {
			r->invalid++;
			r->have_last = 0;
			if (csv) fprintf(csv, ",%ld,%ld,", mv, ma);
			continue;
		}
		double mw = (double)mv * (double)ma / 1000.0;
		if (integrate && r->have_last)
			r->energy_j += (r->last_mw + mw) / 2.0 * dt / 1000.0;
		r->last_mw = mw;
		r->have_last = 1;
		if (csv)
			fprintf(csv, ",%ld,%ld,%.1f", mv, ma, mw);
	}
	for (int i = 0; i < nclks; i++)
		if (csv)
			fprintf(csv, ",%ld", read_fd_long(clks[i].fd));
	if (csv)
		fprintf(csv, "\n");
}

static void sleep_until(double t)
{
	struct timespec ts;
	ts.tv_sec = (time_t)t;
	ts.tv_nsec = (long)((t - (double)ts.tv_sec) * 1e9);
	while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &ts, NULL) == EINTR && !stop_flag)
		;
}

/* Average power per rail over `secs` seconds with nothing else launched. */
static void measure_idle(double secs, double interval_s)
{
	double sum[MAX_RAILS] = {0};
	long n = 0;
	double t_next = now_s(), t_end = t_next + secs;
	while (!stop_flag && t_next < t_end) {
		sleep_until(t_next);
		sample(NULL, t_next, 0, 0);
		for (int i = 0; i < nrails; i++)
			if (rails[i].have_last) sum[i] += rails[i].last_mw;
		n++;
		t_next += interval_s;
	}
	for (int i = 0; i < nrails; i++) {
		rails[i].idle_mw = n ? sum[i] / n : 0;
		rails[i].have_last = 0;
	}
}

static void usage(const char *p)
{
	fprintf(stderr,
		"usage: %s [--list] [-i ms] [-d secs] [--idle secs] [-o out.csv] [-s summary.json] [-- cmd args...]\n"
		"  -i ms       sample interval (default 10)\n"
		"  -d secs     sample for a fixed time when no command is given (default: until Ctrl-C)\n"
		"  --idle secs measure an idle baseline first and report energy above it\n"
		"  -o file     write every sample as CSV\n"
		"  -s file     write the summary as JSON (also printed to stderr)\n", p);
}

static double positive_arg(const char *arg)
{
	char *end;
	errno = 0;
	double value = strtod(arg, &end);
	if (errno || end == arg || *end || !isfinite(value) || value <= 0 || value > 1e9) {
		fprintf(stderr, "jpower: invalid time value: %s\n", arg);
		exit(2);
	}
	return value;
}

int main(int argc, char **argv)
{
	double interval_ms = 10, duration = 0, idle_secs = 0;
	const char *csv_path = NULL, *json_path = NULL;
	int list = 0, opt;
	static struct option lopts[] = {
		{"list", no_argument, 0, 'l'},
		{"idle", required_argument, 0, 'I'},
		{"help", no_argument, 0, 'h'},
		{0, 0, 0, 0},
	};

	if (getenv("JPOWER_SYSFS_ROOT"))
		root = getenv("JPOWER_SYSFS_ROOT");

	while ((opt = getopt_long(argc, argv, "+i:d:o:s:h", lopts, NULL)) != -1) {
		switch (opt) {
		case 'i': interval_ms = positive_arg(optarg); break;
		case 'd': duration = positive_arg(optarg); break;
		case 'o': csv_path = optarg; break;
		case 's': json_path = optarg; break;
		case 'l': list = 1; break;
		case 'I': idle_secs = positive_arg(optarg); break;
		default: usage(argv[0]); return opt == 'h' ? 0 : 2;
		}
	}
	if (interval_ms < 1)
		interval_ms = 1;

	discover_rails();
	discover_clocks();
	if (list) {
		list_sensors();
		return 0;
	}
	if (!nrails) {
		fprintf(stderr, "jpower: no ina3221 rails found under %s/sys/class/hwmon\n", root);
		return 1;
	}

	signal(SIGINT, on_signal);
	signal(SIGTERM, on_signal);

	const double dt = interval_ms / 1000.0;
	if (idle_secs > 0)
		measure_idle(idle_secs, dt);
	if (stop_flag)
		return 1;
	if (csv_path && json_path && !strcmp(csv_path, json_path)) {
		fprintf(stderr, "jpower: CSV and JSON need distinct paths\n");
		return 2;
	}

	FILE *csv = NULL;
	if (csv_path) {
		csv = fopen(csv_path, "we");
		if (!csv) {
			perror(csv_path);
			return 1;
		}
		csv_header(csv);
		if (!strcmp(csv_path, "/dev/stdout"))
			fflush(csv);
	}

	FILE *js = json_path ? fopen(json_path, "we") : NULL;
	if (json_path && !js) {
		perror(json_path);
		if (csv) fclose(csv);
		return 1;
	}
	pid_t child = -1;
	int status = 0;
	if (optind < argc) {
		child = fork();
		if (child == 0) {
			execvp(argv[optind], &argv[optind]);
			perror(argv[optind]);
			_exit(127);
		}
		if (child < 0) {
			perror("fork");
			return 1;
		}
	}

	long nsamples = 0, late = 0;
	double t0 = now_s(), t_next = t0, t_prev = t0, t_last = t0;
	double first = 0;
	for (;;) {
		sleep_until(t_next);
		double t = now_s();
		if (!nsamples) first = t;
		if (t - t_next > dt)
			late++;
		sample(csv, t, t - t_prev, 1);
		if (csv && !strcmp(csv_path, "/dev/stdout"))
			fflush(csv);
		t_prev = t_last = t;
		nsamples++;
		if (stop_flag)
			break;
		if (child > 0) {
			pid_t w = waitpid(child, &status, WNOHANG);
			if (w == child)
				break;
		} else if (duration > 0 && t - t0 >= duration) {
			break;
		}
		t_next += dt;
		if (t_next < t) /* fell behind: resync instead of bursting */
			t_next = t + dt;
	}
	if (child > 0 && stop_flag) {
		kill(child, SIGTERM);
		waitpid(child, &status, 0);
	}
	int failed = 0;
	if (csv) {
		failed = ferror(csv);
		if (fclose(csv)) failed = 1;
		if (failed) fprintf(stderr, "jpower: CSV write failed\n");
	}

	double elapsed = t_last - first;
	if (elapsed <= 0) failed = 1;
	FILE *outs[2] = {stderr, js};
	for (int k = 0; k < 2; k++) {
		FILE *o = outs[k];
		if (!o)
			continue;
		fprintf(o, "{\n  \"duration_s\": %.4f,\n  \"samples\": %ld,\n  \"late_samples\": %ld,\n"
			"  \"interval_ms\": %.2f,\n", elapsed, nsamples, late, interval_ms);
		if (child > 0)
			fprintf(o, "  \"exit_status\": %d,\n",
				WIFEXITED(status) ? WEXITSTATUS(status) : -1);
		fprintf(o, "  \"rails\": {\n");
		for (int i = 0; i < nrails; i++) {
			struct rail *r = &rails[i];
			if (r->invalid || elapsed <= 0) {
				failed = 1;
				fprintf(o, "    \"%s\": {\"energy_j\": null, \"avg_mw\": null, "
					"\"invalid_samples\": %ld}%s\n",
					r->name, r->invalid, i + 1 < nrails ? "," : "");
				continue;
			}
			double above = r->energy_j - r->idle_mw / 1000.0 * elapsed;
			fprintf(o, "    \"%s\": {\"energy_j\": %.4f, \"avg_mw\": %.1f",
				r->name, r->energy_j, elapsed > 0 ? r->energy_j * 1000.0 / elapsed : 0);
			if (idle_secs > 0)
				fprintf(o, ", \"idle_mw\": %.1f, \"energy_above_idle_j\": %.4f",
					r->idle_mw, above);
			fprintf(o, "}%s\n", i + 1 < nrails ? "," : "");
		}
		fprintf(o, "  }\n}\n");
	}
	if (js) {
		if (ferror(js)) failed = 1;
		if (fclose(js)) failed = 1;
	}
	/* No sum across rails: on the Orin Nano dev kit VDD_IN already includes
	 * the other rails, so a sum would double count. */

	if (child > 0 && (!WIFEXITED(status) || WEXITSTATUS(status)))
		return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
	return failed || stop_flag ? 1 : 0;
}
