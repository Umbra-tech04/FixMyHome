"""B4: a feltöltött kép mentéskor JPEG lesz, legfeljebb 1600 px, EXIF szerint elforgatva."""

import tempfile
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from listings.models import AdImage, Category
from listings.tests.test_sprint1 import make_ad, make_user


def upload(name, image, fmt, **save_args):
    out = BytesIO()
    image.save(out, fmt, **save_args)
    return SimpleUploadedFile(name, out.getvalue(), f"image/{fmt.lower()}")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class ImageResizeTests(TestCase):
    def setUp(self):
        self.ad = make_ad(make_user("anna@example.com"))

    def stored(self, file):
        image = AdImage.objects.create(ad=self.ad, image=file)
        image.refresh_from_db()
        return image, Image.open(image.image.path)

    def test_big_transparent_png_becomes_a_smaller_white_backed_jpeg(self):
        png = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
        image, stored = self.stored(upload("nagy.png", png, "PNG"))
        self.assertTrue(image.image.name.endswith(".jpg"))
        self.assertEqual((stored.format, stored.size), ("JPEG", (1600, 900)))
        self.assertGreater(min(stored.getpixel((10, 10))), 240)  # fehér, nem fekete

    def test_exif_rotation_is_applied(self):
        exif = Image.Exif()
        exif[0x0112] = 6  # Orientation: 90°-kal elforgatva
        __, stored = self.stored(upload("telefon.jpg", Image.new("RGB", (200, 100)), "JPEG", exif=exif))
        self.assertEqual(stored.size, (100, 200))

    def test_small_image_keeps_its_size(self):
        __, stored = self.stored(upload("kicsi.png", Image.new("RGB", (300, 200), "red"), "PNG"))
        self.assertEqual((stored.format, stored.size), ("JPEG", (300, 200)))

    def test_upload_through_the_ad_form(self):
        self.client.force_login(self.ad.owner)
        self.client.post(reverse("listings:ad_create"), {
            "title": "Csap", "description": "Csöpög.", "category": Category.objects.get(name="Vízszerelő").pk,
            "location_text": "Szabadka", "images": [upload("nagy.png", Image.new("RGB", (3000, 2000)), "PNG")],
        })
        stored = Image.open(AdImage.objects.get().image.path)
        self.assertEqual((stored.format, stored.size), ("JPEG", (1600, 1067)))

    def test_a_decompression_bomb_is_refused_by_the_form(self):
        # 81 megapixels in a few hundred kB: over twice Image.MAX_IMAGE_PIXELS, so Pillow does not even decode it.
        bomb = upload("bomba.png", Image.new("L", (9000, 9000)), "PNG")
        self.assertLess(bomb.size, 1_000_000)
        self.client.force_login(self.ad.owner)
        response = self.client.post(reverse("listings:ad_create"), {
            "title": "Csap", "description": "Csöpög.", "category": Category.objects.get(name="Vízszerelő").pk,
            "location_text": "Szabadka", "images": [bomb],
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors["images"])
        self.assertFalse(AdImage.objects.exists())

    def test_a_big_jpeg_is_shrunk_too(self):
        __, stored = self.stored(upload("nagy.jpg", Image.new("RGB", (4000, 3000), "blue"), "JPEG"))
        self.assertEqual((stored.format, stored.size), ("JPEG", (1600, 1200)))
