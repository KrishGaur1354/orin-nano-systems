// SPDX-License-Identifier: GPL-2.0
/*
 * inferboost: a phase-aware cpufreq governor for edge inference.
 *
 * The governor holds every policy it runs on at a low "floor" frequency and
 * jumps to policy->max while user space says an inference phase is running:
 *
 *   echo inferboost > /sys/devices/system/cpu/cpufreq/policy0/scaling_governor
 *   echo 1 > /sys/module/inferboost/parameters/boost    # inference starts
 *   echo 0 > /sys/module/inferboost/parameters/boost    # inference ends
 *
 * floor_khz (0 = policy->min) is clamped to each policy's limits. The point of
 * the experiment is to compare energy per clip against schedutil, performance
 * and powersave on the same workload, measured with jpower.
 *
 * Locking: the cpufreq core calls our callbacks with policy->rwsem held, so
 * they use __cpufreq_driver_target(). A boost change from sysfs goes through
 * cpufreq_update_policy(), which takes the rwsem itself and calls ->limits().
 */
#define pr_fmt(fmt) KBUILD_MODNAME ": " fmt

#include <linux/atomic.h>
#include <linux/cpu.h>
#include <linux/cpufreq.h>
#include <linux/cpumask.h>
#include <linux/module.h>
#include <linux/moduleparam.h>

static bool boost;
static unsigned int floor_khz;
static atomic_t active_policies = ATOMIC_INIT(0);
static atomic_t transitions = ATOMIC_INIT(0);

static unsigned int inferboost_target(struct cpufreq_policy *policy)
{
	unsigned int lo;

	if (READ_ONCE(boost))
		return policy->max;
	lo = READ_ONCE(floor_khz);
	if (!lo || lo < policy->min)
		return policy->min;
	return lo > policy->max ? policy->max : lo;
}

static void inferboost_limits(struct cpufreq_policy *policy)
{
	unsigned int f = inferboost_target(policy);

	pr_debug("policy%u -> %u kHz\n", policy->cpu, f);
	__cpufreq_driver_target(policy, f, CPUFREQ_RELATION_L);
}

static int inferboost_start(struct cpufreq_policy *policy)
{
	atomic_inc(&active_policies);
	return 0;
}

static void inferboost_stop(struct cpufreq_policy *policy)
{
	atomic_dec(&active_policies);
}

static struct cpufreq_governor inferboost_gov = {
	.name	= "inferboost",
	.start	= inferboost_start,
	.stop	= inferboost_stop,
	.limits	= inferboost_limits,
	.owner	= THIS_MODULE,
	.flags	= CPUFREQ_GOV_STRICT_TARGET,
};

/* Re-evaluate every policy once (not once per CPU). */
static void inferboost_refresh_all(void)
{
	cpumask_var_t done;
	unsigned int cpu;

	if (!atomic_read(&active_policies))
		return;
	if (!zalloc_cpumask_var(&done, GFP_KERNEL))
		return;

	cpus_read_lock();
	for_each_online_cpu(cpu) {
		struct cpufreq_policy *policy;

		if (cpumask_test_cpu(cpu, done))
			continue;
		policy = cpufreq_cpu_get(cpu);
		if (!policy)
			continue;
		cpumask_or(done, done, policy->cpus);
		cpufreq_cpu_put(policy);
		cpufreq_update_policy(cpu);
	}
	cpus_read_unlock();
	free_cpumask_var(done);
}

static int boost_set(const char *val, const struct kernel_param *kp)
{
	bool old = READ_ONCE(boost);
	int ret = param_set_bool(val, kp);

	if (ret)
		return ret;
	if (old != READ_ONCE(boost)) {
		atomic_inc(&transitions);
		inferboost_refresh_all();
	}
	return 0;
}

static int floor_set(const char *val, const struct kernel_param *kp)
{
	int ret = param_set_uint(val, kp);

	if (!ret)
		inferboost_refresh_all();
	return ret;
}

static int transitions_get(char *buf, const struct kernel_param *kp)
{
	return sysfs_emit(buf, "%d\n", atomic_read(&transitions));
}

static const struct kernel_param_ops boost_ops = {
	.set = boost_set,
	.get = param_get_bool,
};
static const struct kernel_param_ops floor_ops = {
	.set = floor_set,
	.get = param_get_uint,
};
static const struct kernel_param_ops transitions_ops = {
	.get = transitions_get,
};

module_param_cb(boost, &boost_ops, &boost, 0644);
MODULE_PARM_DESC(boost, "1 while an inference phase runs: hold policy->max");
module_param_cb(floor_khz, &floor_ops, &floor_khz, 0644);
MODULE_PARM_DESC(floor_khz, "frequency outside inference phases (0 = policy->min)");
module_param_cb(transitions, &transitions_ops, NULL, 0444);
MODULE_PARM_DESC(transitions, "number of boost on/off changes since load");

static int __init inferboost_init(void)
{
	return cpufreq_register_governor(&inferboost_gov);
}

static void __exit inferboost_exit(void)
{
	cpufreq_unregister_governor(&inferboost_gov);
}

module_init(inferboost_init);
module_exit(inferboost_exit);

MODULE_AUTHOR("Krish Gaur");
MODULE_DESCRIPTION("Phase-aware cpufreq governor for edge inference");
MODULE_LICENSE("GPL");
