from pathlib import Path
import subprocess
import sys
root=Path(__file__).resolve().parent
subprocess.run([sys.executable,str(root/'runtime/util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_event_mshr_matrix.py'),'--root',str(root)],check=True)
