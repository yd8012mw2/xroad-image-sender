# X-Road Image Sender

This sample program reads images from a dataset directory, randomly selects one image every 10 seconds, and sends it as JSON to an X-Road-backed HTTP endpoint.

## Run

1. Create and activate a virtual environment.
2. Install dependencies with `pip install -r requirements.txt`.
3. Copy `.env.example` to `.env` and update values.
4. Put sample images under the configured dataset directory.
5. Start the sender with `python app.py`.

## Notes

- Supported image types: `jpg`, `jpeg`, `png`
- The payload schema matches the receiver project.
- If dataset images are missing, the program exits with an error.
