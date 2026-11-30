# Similar image search on the real embedding model

Conducted: 261129

## Purpose

Does similar image search return the images a person would call similar when the embeddings come from Google's real model? Every automated test uses `FakeFileEmbedder`, which returns scripted embeddings, so until this test nothing had shown that the real embeddings are useful for the search.

The test also follows the whole path once with nothing faked: the image page uploads to the real backend, the backend embeds each image in the background, and the page asks for the images similar to one.

## Setup

- Commit: `2838692`, plus the work of storage steps 3 and 4, which was not committed yet
- Command: `uv run --no-project --with playwright --with pillow python conduct_test.py`, run from this folder with the backend (`uv run uvicorn app.main:app --port 8000 --loop asyncio:SelectorEventLoop`) and the frontend (`npm run dev`) started first
- Model: `gemini-embedding-2`, asked for 768 numbers per embedding
- Inputs: the six images in `inputs/`, which `conduct_test.py` draws. They are three pairs: two red circles, two blue squares, and two landscapes of hills under a sun.

`conduct_test.py` uploads the six images through the image page, chooses Similar on one image of each pair, saves what the page shows, and deletes the images again. It was run three times on the same day, and the outputs are from the third run. The first two runs showed a layout fault in the image grid, which was fixed in between. The similarities were the same in all three runs.

## Outputs

- `outputs/similar_files.txt`: the file name and the similarity the page showed for every image, for each of the three compared images.
- `outputs/similar_to_red_circle.png`: the page after choosing Similar on `red_circle.png`.

  ![The images similar to red_circle.png](outputs/similar_to_red_circle.png)

- `outputs/similar_to_blue_square.png`: the page after choosing Similar on `blue_square.png`.

  ![The images similar to blue_square.png](outputs/similar_to_blue_square.png)

- `outputs/similar_to_sunset_hills.png`: the page after choosing Similar on `sunset_hills.png`.

  ![The images similar to sunset_hills.png](outputs/similar_to_sunset_hills.png)

## Results

- For each of the three compared images, the other image of its pair came first: 96% for the second red circle, 96% for the second blue square, and 92% for the second landscape.
- Every image outside the pair scored between 67% and 76%. The gap between the pair and the next image was 20 points for the circle and the square, and 17 points for the landscape.
- No image scored below 67%, although a blue square and a landscape have nothing in common for a person. A similarity of 70% therefore says little, and only the order and the gap carry meaning.
- The two shapes scored closer to each other (75% to 76%) than either did to a landscape (67% to 75%).
- Every image had an embedding by the time it was compared. The script asks again for up to a minute while an embedding is missing, and it does not record whether it had to.
- The page showed every similar image from the browser's own copy, since the same page had uploaded them.

## Discussion

Not discussed yet
