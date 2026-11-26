"""Read a Rig 2 Pearl baseline without exporting payout or full miner logs."""
import json
import re
import statistics
import subprocess
import time


def output(*command):
    return subprocess.check_output(command, text=True, timeout=15)


def baseline():
    start = time.time()
    records = []
    for item in range(12):
        value = output("nvidia-smi", "-i", "0000:01:00.0",
                       "--query-gpu=power.draw,temperature.gpu,utilization.gpu,memory.used",
                       "--format=csv,noheader,nounits")
        records.append(tuple(float(part.strip()) for part in value.split(",")))
        if item < 11:
            time.sleep(5)
    logs = subprocess.run(["sudo","-n","docker","logs","--since",str(int(start)-600),"pearl-gpu-01"],
                          text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,check=True,timeout=15).stdout
    submissions = [line for line in logs.splitlines() if re.search(r"\bevent=submit\b",line)]
    rates = [float(v) for v in re.findall(r'\bproof_per_sec="(\d+(?:\.\d+)?) T/s"',logs)]
    results = {"gpu_measurement_seconds": round(time.time()-start,1),
               "pool_observation": "local miner acknowledgements from pool, including 10 minute lookback",
               "accepted": sum(bool(re.search(r"\baccepted=true\b",line)) for line in submissions),
               "rejected": sum(bool(re.search(r"\baccepted=false\b",line)) for line in submissions)}
    results.update({name:round(statistics.mean(col),2) for col,name in zip(zip(*records),
                   ("gpu_watts_mean","gpu_temp_c_mean","gpu_util_pct_mean","gpu_memory_mib_mean"))})
    if rates:
        results["hashrate_th_s_median"] = statistics.median(rates)
    results["container_cpu_ram_last"] = output("sudo","-n","docker","stats","--no-stream","--format",
                                               "{{.CPUPerc}} {{.MemUsage}}","pearl-gpu-01").strip()
    return results


if __name__ == "__main__":
    print(json.dumps(baseline(),indent=2))
