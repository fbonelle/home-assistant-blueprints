# SPDX-License-Identifier: GPL-3.0-only
"""Build every published blueprint from its sources; no runtime Python in Home Assistant."""
from pathlib import Path
import runpy
import versioning

ROOT = Path(__file__).resolve().parent.parent
versioning.sync_minimum_docs()
# Each blueprint family keeps its own version, sources and builder.
for builder in ['build_integration_watchdog', 'build_battery', 'build_device_watch', 'build_notifications', 'build_lighting', 'build_ups_watch']:
    runpy.run_path(str(ROOT / 'tools' / f'{builder}.py'), run_name='__main__')
