import os
import subprocess
import threading
import time
import logging
import sys
from typing import Optional
from .db import get_db_path

logger = logging.getLogger(__name__)

class TestingOrchestrator:
    def __init__(self):
        self.hw_service_process: Optional[subprocess.Popen] = None
        # Determine path to HardwareService.exe
        if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
            hw_bin_dir = os.path.join(sys._MEIPASS, "tools", "hw_service", "bin", "Release", "net10.0", "win-x64", "publish")
        else:
            hw_bin_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools", "hw_service", "bin", "Release", "net10.0", "win-x64", "publish")
        
        self.hw_service_path = os.path.join(hw_bin_dir, "HardwareService.exe")
        
        self.db_path = get_db_path()
        self.is_running = False

    def start_service(self):
        """Starts the C# HardwareService."""
        if self.hw_service_process and self.hw_service_process.poll() is None:
            logger.info("HardwareService is already running.")
            return

        if not os.path.exists(self.hw_service_path):
            logger.error(f"HardwareService executable not found at {self.hw_service_path}")
            return

        try:
            self.hw_service_process = subprocess.Popen(
                [self.hw_service_path, self.db_path],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            
            # Wait for READY signal
            while True:
                line = self.hw_service_process.stdout.readline()
                if "READY" in line:
                    logger.info("HardwareService started and ready.")
                    break
                if not line:
                    logger.error("HardwareService failed to start properly.")
                    break
                    
        except Exception as e:
            logger.error(f"Failed to start HardwareService: {e}")

    def send_command(self, command: str):
        if self.hw_service_process and self.hw_service_process.poll() is None:
            try:
                self.hw_service_process.stdin.write(f"{command}\n")
                self.hw_service_process.stdin.flush()
                logger.debug(f"Sent command to HardwareService: {command}")
            except Exception as e:
                logger.error(f"Failed to send command to HardwareService: {e}", exc_info=True)
        else:
            logger.warning(f"HardwareService is not running (poll={self.hw_service_process.poll() if self.hw_service_process else 'None'}). Cannot send: {command}")

    def start_idle_monitoring(self, run_id: str):
        self.send_command(f"START_IDLE {run_id}")

    def start_idle_test_monitoring(self, run_id: str):
        """Starts idle test monitoring — a dedicated 10-minute passive data collection."""
        self.send_command(f"START_IDLE_TEST {run_id}")

    def start_load_monitoring(self, run_id: str, pm_path: str, sp_path: str):
        self.send_command(f"START_LOAD {run_id}")
        
        # Start PresentMon
        csv_path = os.path.join(os.path.dirname(self.db_path), f"pm_{run_id}.csv")
        self.pm_csv_path = csv_path
        try:
            self.pm_proc = subprocess.Popen([
                pm_path,
                "--process_name", "ffxv.exe",
                "--output_file", csv_path,
                "--stop_existing_session",
                "--no_console_stats",
                "--v1_metrics"
            ], creationflags=subprocess.CREATE_NO_WINDOW)
            logger.info("PresentMon started.")
        except Exception as e:
            logger.error(f"Failed to start PresentMon: {e}")
            
        # Start Benchmark (FFXV)
        try:
            sp_dir = os.path.dirname(sp_path)
            ffxv_cmd = [
                sp_path, 
                "--graphicsIni", r"config\GraphicsConfig_BenchmarkStandard.ini", 
                "-f", 
                "--displayResolution", "1920", "1080", 
                "--renderingResolution", "1920", "1080", 
                "--locale=en"
            ]
            logger.info(f"Starting FFXV Benchmark. CWD: {sp_dir}, CMD: {' '.join(ffxv_cmd)}")
            self.sp_proc = subprocess.Popen(ffxv_cmd, cwd=sp_dir)
            logger.info("Benchmark started. Waiting for it to finish...")
            
            # Wait for Benchmark to close (with timeout to prevent infinite hang)
            try:
                self.sp_proc.wait(timeout=600)
                logger.info(f"Benchmark closed with code: {self.sp_proc.returncode}")
            except subprocess.TimeoutExpired:
                logger.error("Benchmark timed out after 10 minutes! Killing it.")
                self.sp_proc.kill()
                
        except Exception as e:
            logger.error(f"Failed to start FFXV Benchmark: {e}", exc_info=True)

    def stop_monitoring(self):
        self.send_command("STOP")
        # Ensure PresentMon is also killed if it didn't exit
        if hasattr(self, 'pm_proc') and self.pm_proc.poll() is None:
            self.pm_proc.terminate()

    def shutdown(self):
        if self.hw_service_process and self.hw_service_process.poll() is None:
            self.send_command("EXIT")
            self.hw_service_process.wait(timeout=5)
            logger.info("HardwareService shutdown complete.")
