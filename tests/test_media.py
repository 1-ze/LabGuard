import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image, PngImagePlugin

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from labguard.media import ImageStore, MediaValidationError, prepare_image  # noqa: E402


def png_bytes(size=(32, 24)):
    output = BytesIO()
    Image.new("RGB", size, "white").save(output, format="PNG")
    return output.getvalue()


class MediaTests(unittest.TestCase):
    def test_valid_image_and_hash(self):
        prepared = prepare_image(png_bytes(), "image/png")
        self.assertEqual((prepared.width, prepared.height), (32, 24))
        self.assertEqual(len(prepared.sha256), 64)

    def test_png_text_metadata_is_removed(self):
        output = BytesIO()
        info = PngImagePlugin.PngInfo()
        info.add_text("private_note", "location and owner")
        Image.new("RGB", (32, 24)).save(output, format="PNG", pnginfo=info)
        prepared = prepare_image(output.getvalue(), "image/png")
        with Image.open(BytesIO(prepared.data)) as clean:
            self.assertNotIn("private_note", clean.info)

    def test_jpeg_orientation_applied_and_exif_removed(self):
        output = BytesIO()
        exif = Image.Exif()
        exif[274] = 6
        exif[315] = "private owner"
        Image.new("RGB", (40, 20)).save(output, format="JPEG", exif=exif)
        prepared = prepare_image(output.getvalue(), "image/jpeg")
        self.assertEqual((prepared.width, prepared.height), (20, 40))
        with Image.open(BytesIO(prepared.data)) as clean:
            self.assertFalse(clean.getexif())

    def test_content_type_mismatch(self):
        with self.assertRaisesRegex(MediaValidationError, "content_type_mismatch"):
            prepare_image(png_bytes(), "image/jpeg")

    def test_fake_image_rejected(self):
        with self.assertRaisesRegex(MediaValidationError, "invalid_image"):
            prepare_image(b"<script>not an image</script>", "image/png")

    def test_truncated_image_rejected(self):
        with self.assertRaisesRegex(MediaValidationError, "invalid_image"):
            prepare_image(png_bytes()[:40], "image/png")

    def test_empty_image_rejected(self):
        with self.assertRaisesRegex(MediaValidationError, "empty_image"):
            prepare_image(b"", "image/png")

    def test_byte_limit(self):
        with self.assertRaisesRegex(MediaValidationError, "image_too_large"):
            prepare_image(png_bytes(), "image/png", max_bytes=10)

    def test_pixel_limit(self):
        with self.assertRaisesRegex(MediaValidationError, "image_pixel_limit"):
            prepare_image(png_bytes(), "image/png", max_pixels=10)

    def test_animated_png_rejected(self):
        output = BytesIO()
        Image.new("RGB", (10, 10), "red").save(
            output,
            format="PNG",
            save_all=True,
            append_images=[Image.new("RGB", (10, 10), "blue")],
            duration=100,
        )
        with self.assertRaisesRegex(MediaValidationError, "animated_image_not_supported"):
            prepare_image(output.getvalue(), "image/png")

    def test_single_side_limit(self):
        with self.assertRaisesRegex(MediaValidationError, "image_dimension_limit"):
            prepare_image(png_bytes((8193, 1)), "image/png")

    def test_uuid_collision_does_not_delete_existing_file(self):
        with tempfile.TemporaryDirectory() as folder:
            store = ImageStore(Path(folder))
            media_id = "a" * 32
            path = store.path_for(media_id)
            path.write_bytes(b"existing file")
            with patch("labguard.media.uuid4") as uuid:
                uuid.return_value.hex = media_id
                with self.assertRaises(FileExistsError):
                    store.save(prepare_image(png_bytes(), "image/png"))
            self.assertEqual(path.read_bytes(), b"existing file")

    def test_path_traversal_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(MediaValidationError):
                ImageStore(Path(folder)).path_for("../../private")


if __name__ == "__main__":
    unittest.main()
