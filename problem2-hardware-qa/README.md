# Hardware Q&A Assistant

A terminal chatbot that answers questions about your laptop's hardware, using a **local model** (qwen2.5:3b on Ollama).

## Run it

- You need **Python 3** and **Ollama**
- Get the model: **ollama pull qwen2.5:3b**
- Start: **python3 hwqa.py**

## How it works

- The model only **picks a tool**: CPU, memory, storage or GPU
- The tool runs a **fixed command** (lscpu, lsblk, lspci, nvidia-smi, dmidecode)
- Python **parses the output** into structured data
- The model answers **from that data**, and remembers the chat for follow-ups

## Safety and privacy

- **Read-only, allow-listed** commands, run without a shell
- User text **never becomes a command**
- **Root** is only used for dmidecode, through "sudo -n" (run "sudo -v" first)
- Everything runs **locally**, so no data leaves the machine

## Accuracy

- Missing tools or data are reported as **"I don't know"**
- **Problem found:** the model said RAM could not be added when the data was only unavailable
- **Fix:** that case is now answered in code, not by the model

## Limitations

- Built and tried on **WSL 2**, which hides RAM slots and the real disk type
- **Not tested on native Linux** yet
- The dmidecode parser was checked on **sample output only**
- A small model can sometimes word answers badly or pick the wrong tool
- The RAM upgrade check understands **English only**
