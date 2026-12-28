# Third-Party Notices

## VW_Flash

Portions of this application (`backend/connections/`, the ECU polling
protocol implemented in `backend/logger_engine.py`, and the `parameters_*.csv`
files in `configs/`, which are unmodified copies) are taken or adapted from
[VW_Flash](https://github.com/bri3d/VW_Flash) by Brian Ledbetter and
contributors, and from the HSL logging protocol documented there as
originating in [SimosHighSpeedLogger](https://github.com/joeFischetti/SimosHighSpeedLogger)
by `joeFischetti` ("Joedubs").

VW_Flash is licensed under the BSD 2-Clause License:

```
BSD 2-Clause License

Copyright (c) 2022-2024, Brian Ledbetter and contributors
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

## Community parameter lists

`configs/pid_list_*.csv` are community-shared channel lists. Their author and
licence are not known, so this project's MIT licence does not cover them. If one
is yours and you want it credited or removed, please open an issue.

## Everything else in the exe

The Windows exe also contains Python and the packages listed in
`requirements.txt`. Their full licence texts are in `THIRD_PARTY_LICENSES.txt`,
which is attached to every release and bundled inside the exe.

## udsoncan

This application depends on [udsoncan](https://github.com/pylessard/python-udsoncan)
(MIT License) for ISO-TP/UDS connection primitives.

## pyserial

The USB-ISOTP interface depends on [pyserial](https://github.com/pyserial/pyserial)
(BSD-3-Clause License).
