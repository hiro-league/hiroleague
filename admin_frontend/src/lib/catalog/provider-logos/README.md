# Provider logos

Shown by `../provider-logo.svelte`, by provider id (the bundled catalog's `providers`). Each file is named for its
provider's id. They are served by the admin itself, never read from the internet.

- **The SVGs** are `@lobehub/icons-static-svg` 1.107.0 (https://github.com/lobehub/lobe-icons), unchanged, under the MIT
  License below. Google's is the package's `gemini-color`; Voyage's is the one-colour version, since its own dark green can't
  be seen on dark.
- **`jan.webp`** is `web-app/public/images/jan-logo.png` of Jan's repository (https://github.com/janhq/jan), made 64 px.
  Copyright 2025 Menlo Research, Apache License 2.0 (http://www.apache.org/licenses/LICENSE-2.0).

The logos are their owners' trademarks, used here only to name them.

**A new logo:** add its file, then its line in `../provider-logos.ts`. A provider with none gets the neutral icon.

```
MIT License

Copyright (c) 2023 LobeHub

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
