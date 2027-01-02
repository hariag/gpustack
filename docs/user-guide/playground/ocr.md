# Text recognition

Open **Playground → Text recognition**. Choose a model under **Recognition settings** first. The model determines which files you can upload, how pages are processed and which results you can request.

## Choose an input

Upload up to eight images in PNG, JPEG or WebP format. Where supported, you can select one PDF instead of images. The combined upload limit is 32 MiB. Each input image must have at most 20 million pixels.

| Model | Accepted files | How it works |
| --- | --- | --- |
| MinerU | Images only | Select table and formula extraction as needed. Request Markdown, layout JSON or both. |
| DeepSeek-OCR | Images or one PDF | The browser renders the selected PDF pages as images. The application sends each image separately. |
| Unlimited-OCR | Images or one PDF | This profile can send several images in one request. |

## Run and verify

1. For a PDF, enter `1-3,5` to process pages 1, 2, 3 and 5. Leave the range empty for the first eight pages or fewer. Check the preview before starting.
2. For a vision-language model, choose a template for plain text, structured Markdown, tables or JSON. For MinerU, use the extraction switches.
3. Click **Recognize**. Compare names, totals, decimal points and row boundaries with the preview before using the result.

## API requests

MinerU accepts a multipart request to `POST /v1/ocr/file_parse`. Use the route name in `model` and repeat `files` once per image. The response contains `pages` and `text`. Never send a raw PDF to this endpoint.

The other two profiles use `POST /v1/chat/completions`. Use the code view for the selected model to check the request format. If no model is available, confirm that an OCR-capable route is running and that your current organization and account have access.
