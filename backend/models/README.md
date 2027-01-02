# The nets in this folder

| File | What it does | Where it comes from | Licence |
|---|---|---|---|
| `walls.onnx` | Says for each pixel of a floor plan what is there: room, wall, door, window, stairs, open border, furniture | Our own, trained on invented drawings only (`training/train_walls.py`) | As the rest of OmniSpace |
| `words_find.onnx` | Finds words in a picture | PP-OCRv6 small, detection, of [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | Apache 2.0 |
| `words_read.onnx` | Reads one word | PP-OCRv6 small, recognition, of PaddleOCR | Apache 2.0 |
| `words_turn.onnx` | Says whether a word stands on its head | `ch_ppocr_mobile_v2.0_cls`, of PaddleOCR | Apache 2.0 |

The three for words are unchanged copies of the files in the package [rapidocr](https://github.com/RapidAI/RapidOCR) 3.10.1, which saved them for onnxruntime.
Converted from official PaddleOCR models to ONNX and packaged for use with RapidOCR. Copyright of the nets: Baidu and the PaddleOCR authors. The steps around them in `backend/word_reading.py` and `backend/pictures.py` follow those of RapidOCR
(copyright 2021 RapidOCR authors, Apache 2.0), written anew without Pillow, shapely and pyclipper.
The full texts of the licences: [PaddleOCR.LICENSE.txt](PaddleOCR.LICENSE.txt) and [RapidOCR.LICENSE.txt](RapidOCR.LICENSE.txt). Neither project has a NOTICE file. Both texts stay in this folder as long as the files do.

SHA-256, the same as in the list of the package: `words_find.onnx` 090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f,
`words_read.onnx` 6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884, `words_turn.onnx` e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c.

Without these files the app works too: plans are then read by the rules of `backend/plan_sight.py`, and names are typed by a person.
