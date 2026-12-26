# What Khubin is made of

Khubin itself is under the MIT License. It would not work without these. The packages for Mac and Windows carry the full texts of all licences in a folder `licences`.

## Fetched from their makers when Khubin starts for the first time, unchanged

| | By | Licence |
|---|---|---|
| Speech recognition [Pruksa v3.0](https://huggingface.co/geniustree/pruksa) | Genius-Tree Co., Ltd. (บริษัท จีเนียสทรี จำกัด), built on [Pathumma ASR](https://huggingface.co/nectec/Pathumma-asr-rnnt-0.6b) by NECTEC/NSTDA and [Parakeet](https://huggingface.co/nvidia/parakeet-rnnt-0.6b) by NVIDIA and Suno.ai | CC BY-SA 4.0 |
| Reading buttons: PP-OCRv6 tiny (find), th_PP-OCRv5 mobile (read) | PaddlePaddle Authors | Apache-2.0 |
| Reading buttons: OpenThai2.2-OCR-Text | iApp Technology | Apache-2.0 |
| Only for “A model on this computer”: [Qwen3.5 4B](https://huggingface.co/Qwen/Qwen3.5-4B) | Alibaba Cloud | Apache-2.0 |
| The same: [llama.cpp](https://github.com/ggml-org/llama.cpp) | The ggml authors | MIT |
| Voice detection: [Silero VAD](https://github.com/snakers4/silero-vad) | Silero Team | MIT |

## Part of the program

| | Licence |
|---|---|
| Typeface IBM Plex Sans Thai, IBM Corp. | SIL Open Font License 1.1 |
| Python | PSF License |
| ONNX Runtime, truststore, PyObjC (Mac), PyWinRT (Windows) | MIT |
| backports.zstd (Python before 3.14), with Zstandard, Meta Platforms, Inc. | PSF License, BSD |
| aiohttp, multidict, yarl, propcache, frozenlist, aiosignal, flatbuffers | Apache-2.0 |
| cryptography | Apache-2.0 or BSD |
| NumPy, protobuf, idna | BSD |
| pip (only in the download for Ubuntu, to install the others) | MIT |
| Pillow | MIT-CMU |

Changes: none in the files of others. Speech recognition is taken apart in memory when it runs (`khubin/ears/split.py`); its numbers stay as they are.
