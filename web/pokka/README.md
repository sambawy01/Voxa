# Voxa Speak · Private voice

On Apple Silicon with Python 3.12, unzip and run Voxa Speak.command.
From Terminal in this folder you can also use `bash "Voxa Speak.command"`.
On Linux with Python 3.12 and venv, use the same command. On Windows with Python 3.12 use
`py -3.12 -m venv .venv`, then `.venv\Scripts\python -m pip install pokka-tts==1.0.5 certifi`
and `.venv\Scripts\python local.py`. Keep the terminal open. Stop with Ctrl+C.

Install the chosen model once. This downloads pinned model files directly from Hugging Face.
Use the panel opened by the helper on your own trusted computer. Do not expose it to the network.
Reference recordings need 5–60 seconds of speech. Use WAV for best compatibility.
Only clone yourself or consenting speakers. Check pronunciation before using the result.
Clear voice releases the preview and input in the panel. No recording, text, embedding or result
is written by the helper. Saved WAVs, original recordings and browser or OS activity are outside
this control. Delete ~/.voxa/pokka to remove cached models shared with Studio Bot.
The website does not run the model on phones.

Pokka 1.0 by bgub, Apache 2.0. https://github.com/bgub/pokka
Model and notices https://huggingface.co/bgub/pokka
Kyutai Mimi by Kyutai, CC BY 4.0 https://huggingface.co/kyutai/mimi
https://creativecommons.org/licenses/by/4.0/
See voices/ATTRIBUTION.md and assets/LICENSES.md inside each downloaded model for
preset and frontend terms. Check rights before distributing audio.
