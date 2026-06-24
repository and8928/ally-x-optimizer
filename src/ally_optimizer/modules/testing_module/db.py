import sqlite3
import os
import logging
from contextlib import closing
from typing import Optional

import sys

logger = logging.getLogger(__name__)

if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
    # If running as PyInstaller bundle, save DB next to the .exe file
    exe_dir = os.path.dirname(sys.executable)
    DB_PATH = os.path.join(exe_dir, "testing_data.db")
else:
    # Running from source
    DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testing_data.db")

def init_db(db_path: str = DB_PATH):
    """Initializes the SQLite database with required tables."""
    try:
        with closing(sqlite3.connect(db_path)) as conn:
            with conn:
                cursor = conn.cursor()

                # Table for C# service to write high-frequency telemetry
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS HardwareLogs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        run_id TEXT NOT NULL,
                        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                        phase TEXT NOT NULL,
                        sensors_json TEXT NOT NULL
                    )
                ''')

                # Table for Python to write aggregated benchmark results
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS SummaryResults (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        run_id TEXT NOT NULL,
                        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                        benchmark_name TEXT NOT NULL,
                        fps_avg REAL,
                        fps_1_low REAL,
                        fps_01_low REAL,
                        score REAL
                    )
                ''')

                # Table for per-frame data from PresentMon
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS FrameLogs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        run_id TEXT NOT NULL,
                        time_in_seconds REAL,
                        ms_between_presents REAL,
                        ms_between_display_change REAL,
                        ms_until_render_complete REAL,
                        ms_gpu_active REAL
                    )
                ''')

                # Index to speed up querying frame logs by run_id
                cursor.execute('CREATE INDEX IF NOT EXISTS idx_framelogs_runid ON FrameLogs(run_id)')

                # Table for idle (passive) test summaries — battery_power_avg is
                # part of the schema from the start, so no ALTER migration needed.
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS IdleSummary (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        run_id TEXT NOT NULL,
                        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                        duration_seconds INTEGER NOT NULL,
                        cpu_load_avg REAL,
                        gpu_load_avg REAL,
                        cpu_temp_avg REAL,
                        gpu_temp_avg REAL,
                        ram_used_avg REAL,
                        gpu_mem_used_avg REAL,
                        sample_count INTEGER,
                        battery_power_avg REAL
                    )
                ''')

                # Migration for databases created before battery_power_avg existed:
                # add the column only if it is actually missing (no blind except).
                existing_cols = {row[1] for row in cursor.execute("PRAGMA table_info(IdleSummary)")}
                if "battery_power_avg" not in existing_cols:
                    cursor.execute('ALTER TABLE IdleSummary ADD COLUMN battery_power_avg REAL')

        logger.info(f"Database initialized successfully at {db_path}")
    except Exception as e:
        logger.error(f"Failed to initialize database: {e}")

def get_db_path() -> str:
    return DB_PATH

def save_summary(run_id: str, benchmark_name: str, fps_avg: float, fps_1_low: float, fps_01_low: float = 0.0, score: float = 0.0):
    """Saves the final parsed benchmark results to the SummaryResults table."""
    try:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            with conn:
                conn.execute('''
                    INSERT INTO SummaryResults (run_id, benchmark_name, fps_avg, fps_1_low, fps_01_low, score)
                    VALUES (?, ?, ?, ?, ?, ?)
                ''', (run_id, benchmark_name, fps_avg, fps_1_low, fps_01_low, score))
        logger.info(f"Saved summary for run {run_id}")
    except Exception as e:
        logger.error(f"Failed to save summary: {e}")

def save_frametimes(run_id: str, csv_filepath: str):
    """Parses the PresentMon CSV and saves every frame into the FrameLogs table."""
    import csv
    if not os.path.exists(csv_filepath):
        logger.warning(f"CSV file not found for FrameLogs: {csv_filepath}")
        return
        
    try:
        records = []
        with open(csv_filepath, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    time_in_seconds = float(row.get('TimeInSeconds', 0))
                    ms_between_presents = float(row.get('msBetweenPresents', 0) or 0)
                    ms_between_display = float(row.get('msBetweenDisplayChange', 0) or 0)
                    ms_render = float(row.get('msUntilRenderComplete', 0) or 0)
                    ms_gpu = float(row.get('msGPUActive', 0) or 0)

                    records.append((
                        run_id,
                        time_in_seconds,
                        ms_between_presents,
                        ms_between_display,
                        ms_render,
                        ms_gpu
                    ))
                except ValueError:
                    pass

        if records:
            with closing(sqlite3.connect(DB_PATH)) as conn:
                with conn:
                    conn.executemany('''
                        INSERT INTO FrameLogs (run_id, time_in_seconds, ms_between_presents, ms_between_display_change, ms_until_render_complete, ms_gpu_active)
                        VALUES (?, ?, ?, ?, ?, ?)
                    ''', records)
            logger.info(f"Saved {len(records)} frame logs for run {run_id}")
    except Exception as e:
        logger.error(f"Failed to save frame logs: {e}")


def save_idle_summary(run_id: str, duration_seconds: int):
    """Aggregates HardwareLogs for an idle test run and saves a summary to IdleSummary."""
    hw_stats = get_run_hardware_stats_idle(run_id)
    if not hw_stats:
        logger.warning(f"No hardware data to summarize for idle run {run_id}")
        return
    
    try:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            with conn:
                conn.execute('''
                    INSERT INTO IdleSummary (run_id, duration_seconds, cpu_load_avg, gpu_load_avg,
                                             cpu_temp_avg, gpu_temp_avg, ram_used_avg, gpu_mem_used_avg, sample_count, battery_power_avg)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (
                    run_id, duration_seconds,
                    hw_stats.get('cpu_load_avg', 0),
                    hw_stats.get('gpu_load_avg', 0),
                    hw_stats.get('cpu_temp_avg', 0),
                    hw_stats.get('gpu_temp_avg', 0),
                    hw_stats.get('ram_used_avg', 0),
                    hw_stats.get('gpu_mem_used_avg', 0),
                    hw_stats.get('sample_count', 0),
                    hw_stats.get('battery_power_avg', 0)
                ))
        logger.info(f"Saved idle summary for run {run_id}")
    except Exception as e:
        logger.error(f"Failed to save idle summary: {e}")


def get_run_hardware_stats_idle(run_id: str):
    """Aggregates hardware sensor data from HardwareLogs for an idle test (phase='IdleTest')."""
    import json
    try:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT sensors_json FROM HardwareLogs WHERE run_id = ? AND phase = 'IdleTest'",
                (run_id,)
            )
            rows = cursor.fetchall()

        if not rows:
            return None

        sensor_sums = {}
        sensor_counts = {}
        for (sensors_json,) in rows:
            try:
                data = json.loads(sensors_json)
                for key, val in data.items():
                    if isinstance(val, (int, float)):
                        sensor_sums[key] = sensor_sums.get(key, 0.0) + val
                        sensor_counts[key] = sensor_counts.get(key, 0) + 1
            except (json.JSONDecodeError, TypeError):
                continue

        averages = {}
        for key in sensor_sums:
            count = sensor_counts[key]
            if count > 0:
                averages[key] = round(sensor_sums[key] / count, 2)

        cpu_total = None
        gpu_load = None
        gpu_temp = None
        cpu_temp = None
        gpu_mem_used = None
        ram_used = None
        battery_power = None

        for key, val in averages.items():
            k = key.lower()
            if 'cpu total' in k and cpu_total is None:
                cpu_total = val
            if 'd3d 3d' in k and gpu_load is None:
                gpu_load = val
            if 'gpu vr soc' in k and gpu_temp is None:
                gpu_temp = val
            if 'tctl' in k or 'tdie' in k:
                cpu_temp = val
            if 'gpu memory used' in k and gpu_mem_used is None:
                gpu_mem_used = val
            if k.startswith('total memory') and 'used' in k:
                ram_used = val
            if 'battery' in k and ('discharge' in k or 'charge rate' in k):
                # Typically LibreHardwareMonitor reports battery discharge rate in watts.
                # If negative, we might take absolute.
                battery_power = abs(val)

        return {
            "cpu_load_avg": cpu_total or 0.0,
            "gpu_load_avg": gpu_load or 0.0,
            "cpu_temp_avg": cpu_temp or 0.0,
            "gpu_temp_avg": gpu_temp or 0.0,
            "gpu_mem_used_avg": gpu_mem_used or 0.0,
            "ram_used_avg": ram_used or 0.0,
            "battery_power_avg": battery_power or 0.0,
            "all_averages": averages,
            "sample_count": len(rows)
        }
    except Exception as e:
        logger.error(f"Failed to get idle hardware stats for {run_id}: {e}")
        return None


def get_all_idle_runs():
    """Returns all idle test summaries."""
    try:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT run_id, timestamp, duration_seconds, cpu_load_avg, gpu_load_avg,
                       cpu_temp_avg, gpu_temp_avg, ram_used_avg, gpu_mem_used_avg, sample_count, battery_power_avg
                FROM IdleSummary
                ORDER BY timestamp DESC
            ''')
            rows = cursor.fetchall()
        return rows
    except Exception as e:
        logger.error(f"Failed to get idle runs: {e}")
        return []


# ── Analytics query methods ──────────────────────────────────────────────

def get_all_runs():
    """Returns a list of all run_ids with their timestamps and benchmark names."""
    try:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT run_id, timestamp, benchmark_name, fps_avg, fps_1_low
                FROM SummaryResults
                ORDER BY timestamp DESC
            ''')
            rows = cursor.fetchall()
        return rows  # List of (run_id, timestamp, benchmark_name, fps_avg, fps_1_low)
    except Exception as e:
        logger.error(f"Failed to get runs: {e}")
        return []


def get_run_summary(run_id: str):
    """Returns summary data for a specific run."""
    try:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM SummaryResults WHERE run_id = ?', (run_id,))
            row = cursor.fetchone()
        if row:
            return {
                "run_id": row[1],
                "timestamp": row[2],
                "benchmark_name": row[3],
                "fps_avg": row[4],
                "fps_1_low": row[5],
                "fps_01_low": row[6],
                "score": row[7]
            }
        return None
    except Exception as e:
        logger.error(f"Failed to get summary for {run_id}: {e}")
        return None


def get_run_hardware_stats(run_id: str):
    """Aggregates hardware sensor data from HardwareLogs JSON for a given run.
    
    Returns a dict with average values for key sensors during 'Load' phase.
    """
    import json
    try:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT sensors_json FROM HardwareLogs WHERE run_id = ? AND phase = 'Load'",
                (run_id,)
            )
            rows = cursor.fetchall()

        if not rows:
            return None

        # Accumulate all sensor values across all snapshots
        sensor_sums = {}
        sensor_counts = {}
        for (sensors_json,) in rows:
            try:
                data = json.loads(sensors_json)
                for key, val in data.items():
                    if isinstance(val, (int, float)):
                        sensor_sums[key] = sensor_sums.get(key, 0.0) + val
                        sensor_counts[key] = sensor_counts.get(key, 0) + 1
            except (json.JSONDecodeError, TypeError):
                continue

        # Compute averages
        averages = {}
        for key in sensor_sums:
            count = sensor_counts[key]
            if count > 0:
                averages[key] = round(sensor_sums[key] / count, 2)

        # Extract key metrics with safe fallbacks
        # CPU load — look for "CPU Total" key (contains "CPU Total" in name)
        cpu_total = None
        gpu_load = None
        gpu_temp = None
        cpu_temp = None
        gpu_mem_used = None
        ram_used = None

        for key, val in averages.items():
            k = key.lower()
            # CPU total load (%)
            if 'cpu total' in k and cpu_total is None:
                cpu_total = val
            # GPU D3D 3D utilization (%)
            if 'd3d 3d' in k and gpu_load is None:
                gpu_load = val
            # GPU VR SoC temp or GPU Core temp
            if 'gpu vr soc' in k and gpu_temp is None:
                gpu_temp = val
            # CPU temp
            if 'tctl' in k or 'tdie' in k:
                cpu_temp = val
            # GPU dedicated VRAM used
            if 'gpu memory used' in k and gpu_mem_used is None:
                gpu_mem_used = val
            # Physical RAM used
            if k.startswith('total memory') and 'used' in k:
                ram_used = val

        return {
            "cpu_load_avg": cpu_total or 0.0,
            "gpu_load_avg": gpu_load or 0.0,
            "cpu_temp_avg": cpu_temp or 0.0,
            "gpu_temp_avg": gpu_temp or 0.0,
            "gpu_mem_used_avg": gpu_mem_used or 0.0,
            "ram_used_avg": ram_used or 0.0,
            "all_averages": averages,
            "sample_count": len(rows)
        }
    except Exception as e:
        logger.error(f"Failed to get hardware stats for {run_id}: {e}")
        return None


def get_run_frametime_stats(run_id: str):
    """Calculates frametime statistics from FrameLogs for a given run.
    
    Returns avg frametime, stdev, and percentiles.
    """
    import math
    try:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            cursor = conn.cursor()

            # Get all frametimes, skip first 30 seconds (loading screens)
            cursor.execute('''
                SELECT ms_between_presents, ms_gpu_active, ms_until_render_complete
                FROM FrameLogs
                WHERE run_id = ? AND time_in_seconds > 30 AND ms_between_presents > 0
                ORDER BY time_in_seconds
            ''', (run_id,))
            rows = cursor.fetchall()

        if not rows:
            return None

        frametimes = [r[0] for r in rows]
        gpu_active = [r[1] for r in rows if r[1] > 0]
        render_times = [r[2] for r in rows if r[2] > 0]

        n = len(frametimes)
        ft_avg = sum(frametimes) / n
        ft_stdev = math.sqrt(sum((x - ft_avg) ** 2 for x in frametimes) / n)

        # Percentiles
        frametimes_sorted = sorted(frametimes)
        p99 = frametimes_sorted[int(n * 0.99)] if n > 100 else frametimes_sorted[-1]
        p95 = frametimes_sorted[int(n * 0.95)] if n > 20 else frametimes_sorted[-1]

        # Count "stutters" — frames that took > 2x average
        stutter_threshold = ft_avg * 2.0
        stutter_count = sum(1 for ft in frametimes if ft > stutter_threshold)

        return {
            "frame_count": n,
            "frametime_avg_ms": round(ft_avg, 2),
            "frametime_stdev_ms": round(ft_stdev, 2),
            "frametime_p95_ms": round(p95, 2),
            "frametime_p99_ms": round(p99, 2),
            "stutter_count": stutter_count,
            "stutter_pct": round(stutter_count / n * 100, 2),
            "gpu_active_avg_ms": round(sum(gpu_active) / len(gpu_active), 2) if gpu_active else 0.0,
            "render_avg_ms": round(sum(render_times) / len(render_times), 2) if render_times else 0.0,
        }
    except Exception as e:
        logger.error(f"Failed to get frametime stats for {run_id}: {e}")
        return None


def calculate_scores(run_id: str):
    """Calculates the 3 independent scores for a benchmark run.
    
    Returns:
        dict with performance_score, stability_score, efficiency_score and component details.
    """
    summary = get_run_summary(run_id)
    hw_stats = get_run_hardware_stats(run_id)
    ft_stats = get_run_frametime_stats(run_id)

    scores = {
        "performance": 0,
        "stability": 0,
        "efficiency": 0,
        "details": {}
    }

    # ── 1. Performance Score ──
    # Based on FPS metrics from SummaryResults
    if summary:
        fps_avg = summary.get("fps_avg", 0) or 0
        fps_1_low = summary.get("fps_1_low", 0) or 0
        perf = (fps_avg * 100) + (fps_1_low * 50)
        scores["performance"] = round(perf)
        scores["details"]["fps_avg"] = fps_avg
        scores["details"]["fps_1_low"] = fps_1_low

    # ── 2. Stability Score ──
    # Based on frametime consistency from FrameLogs
    if ft_stats:
        stdev = ft_stats.get("frametime_stdev_ms", 0) or 0
        stutter_pct = ft_stats.get("stutter_pct", 0) or 0
        # Base: 10000 points, penalize for variance and stutters
        stability = 10000 - (stdev * 150) - (stutter_pct * 200)
        stability = max(0, stability)
        scores["stability"] = round(stability)
        scores["details"]["frametime_stdev"] = stdev
        scores["details"]["stutter_pct"] = stutter_pct
        scores["details"]["stutter_count"] = ft_stats.get("stutter_count", 0)
        scores["details"]["frame_count"] = ft_stats.get("frame_count", 0)
        scores["details"]["frametime_avg_ms"] = ft_stats.get("frametime_avg_ms", 0)
        scores["details"]["frametime_p95_ms"] = ft_stats.get("frametime_p95_ms", 0)
        scores["details"]["frametime_p99_ms"] = ft_stats.get("frametime_p99_ms", 0)
        scores["details"]["gpu_active_avg_ms"] = ft_stats.get("gpu_active_avg_ms", 0)

    # ── 3. Efficiency Score ──
    # Based on how much headroom CPU and GPU have (lower load = more efficient)
    if hw_stats:
        cpu_load = hw_stats.get("cpu_load_avg", 0) or 0
        gpu_load = hw_stats.get("gpu_load_avg", 0) or 0
        efficiency = (100 - cpu_load) * 20 + (100 - gpu_load) * 20
        efficiency = max(0, efficiency)
        scores["efficiency"] = round(efficiency)
        scores["details"]["cpu_load_avg"] = cpu_load
        scores["details"]["gpu_load_avg"] = gpu_load
        scores["details"]["cpu_temp_avg"] = hw_stats.get("cpu_temp_avg", 0)
        scores["details"]["gpu_temp_avg"] = hw_stats.get("gpu_temp_avg", 0)
        scores["details"]["gpu_mem_used_avg"] = hw_stats.get("gpu_mem_used_avg", 0)
        scores["details"]["ram_used_avg"] = hw_stats.get("ram_used_avg", 0)
        scores["details"]["hw_sample_count"] = hw_stats.get("sample_count", 0)

    return scores


def get_idle_per_module_stats(run_id: str):
    """Groups all HardwareLogs sensors by hardware module and returns per-module average stats.

    Returns:
        dict with:
          - "modules": dict[str, dict[str, float]]  — module_name → {sensor_name: avg_value}
          - "sample_count": int
        or None if no data.
    """
    import json
    try:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT sensors_json FROM HardwareLogs WHERE run_id = ? AND phase = 'IdleTest'",
                (run_id,)
            )
            rows = cursor.fetchall()

        if not rows:
            return None

        # Accumulate per-sensor sums and counts
        sensor_sums = {}
        sensor_counts = {}
        for (sensors_json,) in rows:
            try:
                data = json.loads(sensors_json)
                for key, val in data.items():
                    if isinstance(val, (int, float)):
                        sensor_sums[key] = sensor_sums.get(key, 0.0) + val
                        sensor_counts[key] = sensor_counts.get(key, 0) + 1
            except (json.JSONDecodeError, TypeError):
                continue

        # Group sensors by hardware module name
        # Keys look like: "AMD Ryzen Z1 Extreme_CPU Total" or "ASUS ROG Ally_Nuvoton NCT6799D_VIN0"
        # Strategy: split by "_", the first part is the hardware name.
        # For motherboard sub-hardware, there are 3 parts: "Mobo_SubHW_SensorName"
        modules = {}
        for key in sensor_sums:
            count = sensor_counts[key]
            avg_val = round(sensor_sums[key] / count, 2) if count > 0 else 0.0

            parts = key.split("_", 1)
            if len(parts) == 2:
                module_name = parts[0]
                sensor_name = parts[1]
            else:
                module_name = "Other"
                sensor_name = key

            if module_name not in modules:
                modules[module_name] = {}
            modules[module_name][sensor_name] = avg_val

        return {
            "modules": modules,
            "sample_count": len(rows)
        }
    except Exception as e:
        logger.error(f"Failed to get per-module idle stats for {run_id}: {e}")
        return None

