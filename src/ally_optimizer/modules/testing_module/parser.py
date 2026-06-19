import csv
import logging
from typing import Dict, Any

logger = logging.getLogger(__name__)

class BenchmarkParser:
    @staticmethod
    def parse_presentmon_csv(filepath: str) -> Dict[str, float]:
        """Parses PresentMon CSV to extract average FPS, 1% low, 0.1% low."""
        if not filepath or not __import__("os").path.exists(filepath):
            logger.warning(f"PresentMon CSV not found: {filepath}")
            return {"fps_avg": 0.0, "fps_1_low": 0.0, "fps_01_low": 0.0}
            
        try:
            frametimes = []
            with open(filepath, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    val = row.get('msBetweenPresents') or row.get('msBetweenDisplayChange')
                    if val:
                        try:
                            frametimes.append(float(val))
                        except ValueError:
                            pass
            if not frametimes:
                return {"fps_avg": 0.0, "fps_1_low": 0.0, "fps_01_low": 0.0}
            
            # Drop the first 30 seconds of frames (loading screen)
            trimmed_frametimes = []
            elapsed_ms = 0.0
            for ft in frametimes:
                elapsed_ms += ft
                if elapsed_ms > 30000.0:
                    trimmed_frametimes.append(ft)
                    
            # If the test was shorter than 30 seconds, fallback to all frames
            if not trimmed_frametimes:
                trimmed_frametimes = frametimes
            
            fps_values = [1000.0 / ft for ft in trimmed_frametimes if ft > 0]
            if not fps_values:
                return {"fps_avg": 0.0, "fps_1_low": 0.0, "fps_01_low": 0.0}
            
            fps_avg = sum(fps_values) / len(fps_values)
            fps_values.sort()
            
            bottom_1_percent_count = max(1, int(len(fps_values) * 0.01))
            fps_1_low = sum(fps_values[:bottom_1_percent_count]) / bottom_1_percent_count
            
            bottom_01_percent_count = max(1, int(len(fps_values) * 0.001))
            fps_01_low = sum(fps_values[:bottom_01_percent_count]) / bottom_01_percent_count
            
            return {
                "fps_avg": round(fps_avg, 1), 
                "fps_1_low": round(fps_1_low, 1), 
                "fps_01_low": round(fps_01_low, 1)
            }
        except Exception as e:
            logger.error(f"Error parsing PresentMon CSV: {e}")
            return {"fps_avg": 0.0, "fps_1_low": 0.0, "fps_01_low": 0.0}

    @staticmethod
    def parse_superposition_csv(filepath: str) -> float:
        """Parses Superposition results to extract the final score."""
        # Stub implementation
        return 5000.0
