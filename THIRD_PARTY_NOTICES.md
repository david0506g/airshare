# Third-party notices

AirShare itself is released under the MIT License (see LICENSE).

## Python

AirShare's installed bundles contain a Python runtime so end users do not need
to install Python separately.

- macOS app: Python 3.9.6, bundled by PyInstaller.
- Windows package: Python 3.13.17 embeddable distribution from python.org.
- License: Python Software Foundation License.
- Full license texts:
  - `licenses/Python-LICENSE.txt` (macOS build)
  - `licenses/Windows-Python-LICENSE.txt` (Windows package)
  - Also included inside the installed App / Windows package.

## PyInstaller

The macOS backend is frozen with PyInstaller 6.22.3 on Python 3.9.6. PyInstaller's bootloader is
distributed under GPL v2 with the PyInstaller bootloader exception, which
permits distributing bundled applications. Full terms:

- `licenses/PyInstaller-COPYING.txt`
- Also copied into `AirShare.app/Contents/Resources/licenses/`.

Copyright (c) 2010-2023, PyInstaller Development Team.
Copyright (c) 2005-2009, Giovanni Bajo.
Based on previous work under copyright (c) 2002 McMillan Enterprises, Inc.

## QR Code Generator for JavaScript

- File: `shared/airshare/web/qrcode.js`
- Version: 1.4.4
- Author: Kazuhiko Arase
- Project: http://www.d-project.com/
- License: MIT

The file is included unmodified. Its header contains the original copyright and
license notice. A copy of the MIT license follows:

```
The MIT License (MIT)

Copyright (c) 2009 Kazuhiko Arase

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
```

## Apple / Microsoft frameworks

The macOS app links against system AppKit, WebKit and Foundation. The Windows
package uses the system browser/WebView shell. These frameworks are part of the
operating system and are not redistributed by AirShare.

## Fonts

AirShare uses only fonts already installed by the operating system. No font
files are redistributed.

## Microsoft .NET 10 (Windows tray application)

The Windows tray application targets .NET 10 and is published
framework-dependent. The Microsoft .NET 10 Desktop Runtime is **not**
redistributed inside the AirShare installer. When it is missing, the installer
downloads the official Microsoft Windows Desktop Runtime installer, verifies
its Authenticode signature, and installs it silently.

- App/runtime license: MIT, Copyright (c) .NET Foundation and Contributors
- Full license: `win/licenses/DotNet-LICENSE.txt`
- Third-party notices: `win/licenses/DotNet-ThirdPartyNotices.txt`
- Runtime download: <https://aka.ms/dotnet/10.0/windowsdesktop-runtime-win-x64.exe>

## Microsoft WebView2 SDK (Windows tray application)

The tray application uses the Microsoft.Web.WebView2 SDK to host the AirShare
UI in a native Windows window.

- Copyright (C) Microsoft Corporation. All rights reserved.
- BSD-style Microsoft license: `win/licenses/WebView2-LICENSE.txt`
- Third-party notices: `win/licenses/WebView2-NOTICE.txt`

The Microsoft Edge WebView2 **Runtime** itself is a Windows platform component
and is installed separately by Microsoft's bootstrapper when it is missing. It
is not redistributed inside this repository.

## MinGW-w64 runtime (Windows service wrapper)

`AirShareService.exe` is a native Win32 service compiled with MinGW-w64 and
statically links the GCC/MinGW runtime libraries under their standard runtime
exception. No MinGW toolchain is required on the target machine.

## Web UI icons and fonts

All interface icons are inline SVG authored for AirShare. The QR encoder is the
vendored MIT-licensed `qrcode-generator` library described above. The UI uses
fonts already present on macOS, Windows and mobile operating systems; no font
files are redistributed.
