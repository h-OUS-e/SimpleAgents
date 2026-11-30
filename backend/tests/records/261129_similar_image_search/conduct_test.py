"""Upload six drawn images through the image page and record which the real model finds similar.

Start the real backend and the frontend first, then run from this folder with
`uv run --no-project --with playwright --with pillow python conduct_test.py`.
It calls the embedding model once per image, which is billed.
"""

from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import Page, expect, sync_playwright

RECORD_PATH = Path(__file__).resolve().parent
INPUTS_PATH = RECORD_PATH / "inputs"
OUTPUTS_PATH = RECORD_PATH / "outputs"
IMAGES_PAGE_URL = "http://localhost:5173/images"
IMAGE_SIZE = 256

# Names the images whose similar images are recorded, one per kind of drawing
COMPARED_FILE_NAMES = ["red_circle.png", "blue_square.png", "sunset_hills.png"]


# Draw the six input images: two red circles, two blue squares, and two landscapes
def draw_input_images() -> list[Path]:
	INPUTS_PATH.mkdir(exist_ok=True)
	white = (250, 251, 248)

	def new_image() -> tuple[Image.Image, ImageDraw.ImageDraw]:
		image = Image.new("RGB", (IMAGE_SIZE, IMAGE_SIZE), white)
		return image, ImageDraw.Draw(image)

	images: dict[str, Image.Image] = {}

	image, draw = new_image()
	draw.ellipse((48, 48, 208, 208), fill=(200, 40, 30))
	images["red_circle.png"] = image

	image, draw = new_image()
	draw.ellipse((120, 30, 220, 130), fill=(215, 60, 45))
	images["small_red_circle.png"] = image

	image, draw = new_image()
	draw.rectangle((56, 56, 200, 200), fill=(39, 71, 216))
	images["blue_square.png"] = image

	image, draw = new_image()
	draw.rectangle((30, 110, 150, 230), fill=(60, 95, 225))
	images["small_blue_square.png"] = image

	# Draw a sun setting behind two hills under an orange sky
	image, draw = new_image()
	draw.rectangle((0, 0, IMAGE_SIZE, 170), fill=(246, 170, 80))
	draw.ellipse((96, 96, 160, 160), fill=(250, 225, 110))
	draw.ellipse((-80, 140, 150, 330), fill=(40, 110, 60))
	draw.ellipse((90, 150, 340, 340), fill=(30, 90, 50))
	images["sunset_hills.png"] = image

	# Draw a sun high over two hills under a blue sky
	image, draw = new_image()
	draw.rectangle((0, 0, IMAGE_SIZE, 170), fill=(120, 180, 240))
	draw.ellipse((170, 24, 226, 80), fill=(252, 236, 140))
	draw.ellipse((-60, 150, 180, 330), fill=(60, 140, 70))
	draw.ellipse((110, 140, 330, 340), fill=(45, 120, 60))
	images["noon_hills.png"] = image

	image_paths: list[Path] = []
	for file_name, image in images.items():
		image.save(INPUTS_PATH / file_name)
		image_paths.append(INPUTS_PATH / file_name)
	return image_paths


# Ask for the images similar to one, trying again while its embedding is still being made
def compare_image(page: Page, file_name: str, similar_image_count: int) -> list[str]:
	tile = page.locator(".image_grid > li", has_text=file_name).last
	for _ in range(20):
		tile.get_by_role("button", name="Similar").click()
		similar_tiles = page.locator(".comparison .file_tile")
		try:
			expect(similar_tiles).to_have_count(similar_image_count, timeout=3000)
			break
		except AssertionError:
			page.locator(".comparison").get_by_role("button", name="Close").click()
			page.wait_for_timeout(1000)
	else:
		raise AssertionError(f"{file_name} was never compared with {similar_image_count} images")

	return [
		" | ".join(part.strip() for part in caption.splitlines() if part.strip())
		for caption in page.locator(".comparison figcaption").all_inner_texts()
	]


def conduct_test() -> None:
	image_paths = draw_input_images()
	OUTPUTS_PATH.mkdir(exist_ok=True)
	similar_file_lines: list[str] = []

	with sync_playwright() as playwright:
		browser = playwright.chromium.launch(channel="msedge")
		page = browser.new_page(viewport={"width": 1280, "height": 1100})
		page.on("dialog", lambda dialog: dialog.accept())
		page.goto(IMAGES_PAGE_URL)

		# Upload every image and wait until the backend has saved them all
		page.locator("input[type=file]").set_input_files(image_paths)
		expect(page.locator(".image_grid .file_tile")).to_have_count(len(image_paths))
		expect(page.locator(".file_tile .notice")).to_have_count(0, timeout=30000)

		# Record the images the real model finds similar to one of each kind
		for file_name in COMPARED_FILE_NAMES:
			similar_files = compare_image(page, file_name, len(image_paths) - 1)
			similar_file_lines.append(f"Similar to {file_name}, most similar first:")
			similar_file_lines.extend(f"  {similar_file}" for similar_file in similar_files)
			similar_file_lines.append("")
			page.screenshot(
				path=OUTPUTS_PATH / f"similar_to_{Path(file_name).stem}.png", full_page=True
			)
			page.locator(".comparison").get_by_role("button", name="Close").click()

		# Delete every uploaded image, so the test leaves nothing in the file library
		for _ in image_paths:
			page.get_by_role("button", name="Delete").first.click()
		expect(page.get_by_text("Images you upload are kept here.")).to_be_visible(timeout=15000)
		browser.close()

	(OUTPUTS_PATH / "similar_files.txt").write_text("\n".join(similar_file_lines), encoding="utf-8")
	print("\n".join(similar_file_lines))


if __name__ == "__main__":
	conduct_test()
