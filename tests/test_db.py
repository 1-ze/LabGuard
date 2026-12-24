import tempfile
import unittest
from pathlib import Path
import sys


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from labguard.db import (  # noqa: E402
    add_roi_version,
    connect,
    create_scene,
    get_active_rois,
    initialize_database,
)
from labguard.roi import NormalizedROI, ROIType  # noqa: E402


class DatabaseTests(unittest.TestCase):
    def test_scene_and_roi_versioning(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            database_path = Path(temporary_directory) / "labguard.sqlite3"
            initialize_database(database_path)

            with connect(database_path) as connection:
                create_scene(
                    connection,
                    scene_id="scene-1",
                    scene_name="Test laboratory",
                    camera_id="camera-1",
                    reference_width=1920,
                    reference_height=1080,
                )
                first = NormalizedROI.build(
                    ROIType.OPERATION_AREA,
                    [(0.1, 0.5), (0.9, 0.5), (0.9, 0.9), (0.1, 0.9)],
                )
                second = NormalizedROI.build(
                    ROIType.OPERATION_AREA,
                    [(0.2, 0.5), (0.8, 0.5), (0.8, 0.9), (0.2, 0.9)],
                )
                self.assertEqual(
                    add_roi_version(
                        connection,
                        roi_id="roi-1",
                        scene_id="scene-1",
                        roi=first,
                        created_by="tester",
                    ),
                    1,
                )
                self.assertEqual(
                    add_roi_version(
                        connection,
                        roi_id="roi-2",
                        scene_id="scene-1",
                        roi=second,
                        created_by="tester",
                    ),
                    2,
                )
                active = get_active_rois(connection, "scene-1")
                self.assertEqual(len(active), 1)
                self.assertEqual(active[0]["roi_id"], "roi-2")
                self.assertEqual(active[0]["version"], 2)


if __name__ == "__main__":
    unittest.main()

