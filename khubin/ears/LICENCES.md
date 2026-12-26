# What the ears are made of

Neither model is part of this folder. Khubin (`khubin/core/models.py`) fetches them from their makers, in exactly the
versions named here, and checks them.

## Speech recognition: Pruksa v3.0

Powered by **Pruksa Thai ASR** by **Genius-Tree Co., Ltd.** (บริษัท จีเนียสทรี จำกัด)
<https://huggingface.co/geniustree/pruksa>, revision `93b82e508fd9ede460cafc64e3742362cc2be490`, files in `onnx_int8/`.

Copyright (c) 2026 Genius-Tree Co., Ltd. Licensed under the Creative Commons Attribution-ShareAlike 4.0 International
licence (CC BY-SA 4.0): <https://creativecommons.org/licenses/by-sa/4.0/>. Personal and commercial use are both allowed.

What we change: nothing in the files. When the program starts, it takes the decoder network apart in memory
(`split.py`) and runs the parts one by one; the numbers in it stay as they are. Whoever passes the model on, changed or
not, has to keep this credit and the maker's notice (`PRUKSA_NOTICE`, stored next to the model), link to the licence, say
what was changed, and put changed versions of the model under the same licence.

Pruksa builds on

- **Pathumma ASR RNNT 0.6B (TH)** by NECTEC / NSTDA, CC BY 4.0, <https://huggingface.co/nectec/Pathumma-asr-rnnt-0.6b>
- **Parakeet RNNT 0.6B (en)** by NVIDIA NeMo and Suno.ai, CC BY 4.0, <https://huggingface.co/nvidia/parakeet-rnnt-0.6b>
- **NVIDIA NeMo** (FastConformer-RNNT), Apache 2.0, <https://github.com/NVIDIA/NeMo>

## Voice detection: Silero VAD 6.3

<https://github.com/snakers4/silero-vad>, commit `63d4a2a7bfce8cd9bb39ed8fa0afcb5236d73e01`, used unchanged.

MIT License. Copyright (c) 2020-present Silero Team

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## Python packages

- **ONNX Runtime** 1.32.0 by Microsoft, MIT, <https://github.com/microsoft/onnxruntime>
- **NumPy** 2.5.5, BSD 3-Clause, <https://numpy.org>

The names of programs and sites in `names.py` belong to their owners; they stand there only so that they are understood.
