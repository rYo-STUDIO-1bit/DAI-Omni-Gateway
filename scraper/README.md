# Omni-Scraper & Data Ingestion Pipeline

An automated data pipeline that uses Chrome automation to extract data from targeted Discord channels and pushes it seamlessly into Obsidian and other AI systems.

## Setup

1. Make sure you have Node.js installed.
2. Run `npm install` to install dependencies.
3. The `.env` file is already configured with your Obsidian vault path (`F:\Coding\2nd Brain Brain`).

## Usage

Start the scraper by running:
```bash
node index.js
```

### Running with Your Default Profile
The script is now configured to use your **main Google Chrome profile** where you are already logged into Discord.

> **CRITICAL WARNING:** You **MUST completely close** all normal Google Chrome windows before running this script. If Chrome is open, it locks the User Data folder, and the script will fail to launch!

Once Chrome is fully closed, run the script and it will launch a browser window using your saved session, meaning it skips the login process entirely and dives straight into scraping.
4. Saves raw JSON backups into the `./data/` folder.
5. Injects highly-structured markdown files directly into your Obsidian Vault under `F:\Coding\2nd Brain Brain\OmniScraper_Ingest`.

## Sinks

- **Obsidian**: Currently fully functional (`sinks/obsidian.js`).
- **Gemini / Hermes**: Coming soon in Phase 4.
