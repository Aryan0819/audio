# ChitraVani

ChitraVani creates a Hindi summary from up to 10 uploaded PDF documents or
images and turns the summary into playable, downloadable WAV audio.

## Run locally

1. Install the packages listed in `requirements.txt`.
2. Set `GEMINI_API_KEY` in a `.env` file.
3. Run `streamlit run app.py`.

Each PDF or image can be up to 20 MB. Review or edit the Hindi summary before
generating its audio.