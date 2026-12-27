# ChitraVani

ChitraVani creates a Hindi summary from up to 10 uploaded PDF documents or
images and turns the summary into playable, downloadable WAV audio.

## Run locally

1. Install the packages listed in `requirements.txt`.
2. Set `GEMINI_API_KEY` in a `.env` file.
3. Run `streamlit run app.py`.

Each PDF or image can be up to 20 MB. Review or edit the Hindi summary before
generating its audio.

## Direct upload for mobile networks

The standard uploader sends files through Streamlit. The optional direct
uploader sends them from the browser to a private Google Cloud Storage bucket,
which can work around networks that interrupt Streamlit's upload request.

1. Create a private Cloud Storage bucket.
2. Create a service account and grant it the **Storage Object User** role on
   that bucket.
3. In Streamlit Cloud, add these values under **App settings > Secrets**:

   ```toml
   GCS_BUCKET_NAME = "your-private-bucket"
   GCS_UPLOAD_PIN = "a-random-secret-at-least-32-characters-long"
   GCS_SERVICE_ACCOUNT_JSON = '''{"type":"service_account", ...}'''
   ```

   Generate a unique, random PIN of at least 32 characters. Put the complete
   downloaded service-account JSON in the triple-quoted value. Never commit
   these secrets or paste them into source code.
4. Configure the bucket's CORS policy to allow `POST` requests from
   `https://kvdtpacuoysx8ekwbn8vwe.streamlit.app`:

   ```json
   [
     {
       "origin": ["https://kvdtpacuoysx8ekwbn8vwe.streamlit.app"],
       "method": ["POST"],
       "responseHeader": ["Content-Type"],
       "maxAgeSeconds": 3600
     }
   ]
   ```
5. Add a bucket lifecycle rule to delete objects under `temporary/` after one
   day. Successfully processed uploads are deleted by the app; the lifecycle
   rule cleans up uploads abandoned before processing.

The app limits direct uploads to 20 MB per file and deletes successfully
processed objects. Cloud Storage charges may apply. The standard uploader
remains available as a fallback.