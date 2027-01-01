# The nets in this folder

| File | What it does | Where it comes from | Licence |
|---|---|---|---|
| `walls.onnx` | Says for each pixel of a floor plan what is there: room, wall, door, window, stairs, open border, furniture | Our own, trained on invented drawings only (`training/train_walls.py`) | As the rest of OmniSpace |
| `words_find.onnx` | Finds words in a picture | PP-OCRv6 small, detection, of [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | Apache 2.0 |
| `words_read.onnx` | Reads one word | PP-OCRv6 small, recognition, of PaddleOCR | Apache 2.0 |
| `words_turn.onnx` | Says whether a word stands on its head | `ch_ppocr_mobile_v2.0_cls`, of PaddleOCR | Apache 2.0 |

The three for words are unchanged copies of the files in the package [rapidocr](https://github.com/RapidAI/RapidOCR) 3.10.1, which saved them for onnxruntime.
Copyright of the nets: Baidu and the PaddleOCR authors. The steps around them in `backend/word_reading.py` and `backend/pictures.py` follow those of RapidOCR
(copyright 2021 RapidOCR authors, Apache 2.0), written anew without Pillow, shapely and pyclipper.
The text of the licence: <https://www.apache.org/licenses/LICENSE-2.0>.

Without these files the app works too: plans are then read by the rules of `backend/plan_sight.py`, and names are typed by a person.
