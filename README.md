# Clothpicker Desktop

Windows wardrobe manager with local photo storage, English and Russian UI, themes and optional ChatGPT styling. Inspired by [Clothpicker for Android](https://github.com/nikosters/clothpicker/tree/v1.1.0). Category artwork adapted from the Flutter wardrobe grid.

Download Clothpicker.exe from Releases and keep it in a writable folder. Wardrobe data stays in %LOCALAPPDATA%/ClothpickerDesktop. When you request identification, the selected photo is sent to OpenAI. Styling sends wardrobe descriptions.

On launch the Windows build checks the latest GitHub release. A newer executable is verified using the embedded Ed25519 public key and installed after exit. Open the same file again to use the update. Offline use is supported.

Push changes to main to build and publish a new release. Configure SIGN_KEY as a GitHub Actions secret corresponding to public.key. Keep the signing key private. Protect main and review workflow changes before merging.

For local development install Python 3.11, PySide6-Essentials, Pillow and cryptography, then run python desktop.py. Source runs skip automatic updates.
