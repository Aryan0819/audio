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

   [GCS_SERVICE_ACCOUNT_JSON]
   type = "service_account"
   project_id = "your-project-id"
   private_key_id = "your-key-id"
   private_key = """-----BEGIN PRIVATE KEY-----
   replace-with-the-service-account-private-key
   -----END PRIVATE KEY-----
   """
   client_email = "uploader@your-project-id.iam.gserviceaccount.com"
   client_id = "your-client-id"
   auth_uri = "https://accounts.google.com/o/oauth2/auth"
   token_uri = "https://oauth2.googleapis.com/token"
   ```

   Copy all fields from the downloaded service-account JSON into the table.
   Generate a unique, random PIN of at least 32 characters. The app also
   accepts the complete JSON file as a triple-quoted
   `GCS_SERVICE_ACCOUNT_JSON` string. Never commit these secrets or paste them
   into source code.
4. Apply the repository's CORS file to your bucket:

   ```powershell
   gcloud storage buckets update gs://YOUR_BUCKET_NAME --cors-file=cors.json
   ```

   The CORS file allows only the app's `POST` upload request. Replace
   `YOUR_BUCKET_NAME` with the value of `GCS_BUCKET_NAME`.
5. Add a bucket lifecycle rule to delete objects under `temporary/` after one
   day. Successfully processed uploads are deleted by the app; the lifecycle
   rule cleans up uploads abandoned before processing.

The app limits direct uploads to 20 MB per file and deletes successfully
processed objects. If the browser cannot reach Cloud Storage directly, it
automatically forwards the file through the app's secured connection to the
same private bucket. The app records the browser error name, status, online
state, and a shortened diagnostic message in its logs. Cloud Storage charges
may apply. The standard uploader remains available as well.