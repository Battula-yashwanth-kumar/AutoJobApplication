# 🚀 Instructions for Setting Up on Your New Laptop

Because we `.gitignore`'d your sensitive credentials and API keys (which is the right thing to do!), simply running `git clone` on your new laptop won't give you a fully working app right away. You will need to manually transfer your secrets and update your start scripts.

Here is the step-by-step guide to get back up and running.

## 1: Push your code on the Old Laptop
First, make sure your code is safe on GitHub:
```bash
# In your RAG directory on the OLD laptop:
git remote add origin https://github.com/YOUR_USERNAME/YOUR_REPO_NAME.git
git branch -M main
git push -u origin main
```

## 2: Clone on the New Laptop
On the new laptop, open your terminal/PowerShell and run:
```bash
# Clone the base code
git clone https://github.com/YOUR_USERNAME/YOUR_REPO_NAME.git
cd RAG
```

## 3: Transfer your Credentials & Secrets
> [!IMPORTANT]
> Since we blocked these from GitHub, you MUST manually copy these files from your old laptop to your new laptop (e.g., using a USB drive, secure email, Dropbox, etc.). 

Copy these files into your new `RAG/rag-resume-agent/` folder:
- `.env`
- `credentials.json`
- `token.json`
- `service-account.json`

## 4: Setup the Backend (Python)
Open a terminal in the `rag-resume-agent` folder:
```bash
cd rag-resume-agent

# Create a virtual environment
python -m venv venv

# Activate it (Windows)
venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
```

### ⚠️ Update Your `start_all.bat`
Your `start_all.bat` script has hardcoded paths pointing directly to `C:\Users\YashwanthKumarBattul\Personal\RAG\...`. 
If your username or folder path changes on the new laptop, **you must edit `start_all.bat`** and replace `YashwanthKumarBattul` with your new username path.

## 5: Setup the Database (PostgreSQL)
Ensure Docker is installed on your new laptop.
```bash
# Inside the rag-resume-agent folder
docker-compose up -d
```

## 6: Setup the Frontend (React/Web)
Open a separate terminal window and navigate to the `Web` folder:
```bash
cd ../Web

# Install npm dependencies
npm install
```

## 7: Run the Application
Now that all secrets are transferred and libraries are installed, you can boot everything up!

```bash
# Inside rag-resume-agent
start_all.bat
```
*(This will automatically spin up your MCP servers, Agents, FastAPI Orchestrator, and your React UI!)*
