import discord
from discord.ext import commands
from discord import app_commands
import aiohttp
import asyncio
import json
import random
import os
from threading import Thread
from flask import Flask

# --- CONFIGURATION ---
# Tokens are loaded from environment variables (Replit Secrets)
DISCORD_BOT_TOKEN = os.environ.get("DISCORD_BOT_TOKEN")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
COMMAND_PREFIX = "!" # The prefix for text commands (e.g., !translate)

# Validate that secrets are configured
if not DISCORD_BOT_TOKEN:
    raise ValueError("❌ DISCORD_BOT_TOKEN not found in secrets! Please add it in Replit Secrets.")
if not GEMINI_API_KEY:
    raise ValueError("❌ GEMINI_API_KEY not found in secrets! Please add it in Replit Secrets.")

# Base URL for the Gemini API
GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-preview-09-2025:generateContent"

# Set up the bot with necessary intents
intents = discord.Intents.default()
intents.message_content = True 

# Create the bot instance
bot = commands.Bot(command_prefix=COMMAND_PREFIX, intents=intents)

# --- FLASK WEB SERVER FOR REPLIT ---
app = Flask(__name__)

@app.route('/')
def home():
    return """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Discord Translation Bot</title>
        <style>
            body {
                font-family: Arial, sans-serif;
                max-width: 800px;
                margin: 50px auto;
                padding: 20px;
                background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                color: white;
            }
            .container {
                background: rgba(255, 255, 255, 0.1);
                padding: 30px;
                border-radius: 10px;
                backdrop-filter: blur(10px);
            }
            h1 { margin-top: 0; }
            .status {
                padding: 10px;
                background: rgba(0, 255, 0, 0.2);
                border-radius: 5px;
                margin: 20px 0;
            }
            .command {
                background: rgba(0, 0, 0, 0.3);
                padding: 10px;
                margin: 10px 0;
                border-radius: 5px;
                font-family: monospace;
            }
            .warning {
                background: rgba(255, 165, 0, 0.2);
                padding: 10px;
                border-radius: 5px;
                margin: 10px 0;
            }
        </style>
    </head>
    <body>
        <div class="container">
            <h1>🌍 Discord Translation Bot</h1>
            <div class="status">
                <strong>Status:</strong> ✅ Bot is running!
            </div>
            <div class="warning">
                <strong>🔒 Security:</strong> Tokens are stored securely in Replit Secrets
            </div>
            <h2>Available Commands:</h2>
            <div class="command">
                /translate [target_language] [text_to_translate]
            </div>
            <div class="command">
                !translate [target_language] [text_to_translate]
            </div>
            <p><strong>Example:</strong> <code>/translate Spanish Hello, how are you?</code></p>
            <h3>Supported Languages:</h3>
            <p>Spanish, French, German, Italian, Portuguese, Japanese, Chinese, Korean, Arabic, Russian, Hindi, and many more!</p>
        </div>
    </body>
    </html>
    """

@app.route('/health')
def health():
    return {'status': 'healthy', 'bot': 'running'}

def run_flask():
    app.run(host='0.0.0.0', port=8080)

# --- HELPER FUNCTION: ASYNCHRONOUS API CALL WITH BACKOFF ---
async def exponential_backoff_fetch(session, url, payload, max_retries=5):
    """
    Handles API fetching with exponential backoff for retries.
    Uses aiohttp for asynchronous requests.
    """
    headers = {'Content-Type': 'application/json'}

    for attempt in range(max_retries):
        try:
            full_url = f"{url}?key={GEMINI_API_KEY}"

            async with session.post(full_url, headers=headers, data=json.dumps(payload), timeout=30) as response:

                if response.status == 200:
                    data = await response.json()
                    try:
                        return data['candidates'][0]['content']['parts'][0]['text']
                    except (IndexError, KeyError):
                        return "Error: Could not parse AI translation output."

                elif response.status in (429, 500, 503):
                    if attempt < max_retries - 1:
                        delay = (2 ** attempt) + random.uniform(0, 1)
                        await asyncio.sleep(delay)
                    else:
                        return f"Error: AI service unavailable after {max_retries} retries ({response.status})."

                else:
                    error_text = await response.text()
                    return f"Error: Gemini API request failed with status {response.status}. Details: {error_text[:200]}..."

        except aiohttp.ClientConnectorError:
            if attempt < max_retries - 1:
                delay = (2 ** attempt) + random.uniform(0, 1)
                await asyncio.sleep(delay)
            else:
                return "Error: Failed to connect to the AI service after multiple attempts."
        except asyncio.TimeoutError:
            return "Error: AI service request timed out."
        except Exception as e:
            return f"Error: An unexpected application error occurred: {str(e)}"

    return "Error: Unexpected issue during API call."


# --- DISCORD HYBRID COMMAND DEFINITION (Handles both / and !) ---

@bot.hybrid_command(name="translate", description="Translates text to a specified target language using AI.")
@app_commands.describe(
    target_language="The language to translate the text into (e.g., Spanish, French).",
    text_to_translate="The full text you want to translate."
)
async def translate_command(ctx: commands.Context, target_language: str, *, text_to_translate: str):
    """
    Handles both the prefix command (!translate) and the slash command (/translate).
    """
    is_slash = ctx.interaction is not None

    if is_slash:
        await ctx.defer(ephemeral=False) # Defer publicly
    else:
        await ctx.send("🌐 Translating... one moment!", delete_after=5.0)

    system_prompt = {
        "parts": [{"text": "You are a professional and accurate language translator. Your sole purpose is to provide the translated text. Do not include any introductory phrases, explanations, or formatting like quotes or titles. Only output the final translated text."}]
    }
    user_query = f"Translate the following text into **{target_language}**: \"{text_to_translate}\""

    payload = {
        "contents": [{"parts": [{"text": user_query}]}],
        "systemInstruction": system_prompt
    }

    async with aiohttp.ClientSession() as session:
        translated_text = await exponential_backoff_fetch(session, GEMINI_API_URL, payload)

    if translated_text.startswith("Error"):
        if is_slash:
            await ctx.send(translated_text, ephemeral=True)
        else:
            await ctx.send(f"❌ Translation failed: {translated_text}")
        return

    embed = discord.Embed(
        title="🌍 AI Translation Result",
        color=discord.Color.blue()
    )
    embed.add_field(name="Original Text", value=text_to_translate[:1024], inline=False)
    embed.add_field(name=f"Translation ({target_language})", value=translated_text[:1024], inline=False)
    embed.set_footer(text="Powered by Gemini AI")

    if is_slash:
        await ctx.send(embed=embed)
    else:
        await ctx.send(embed=embed)


# --- BOT EVENT HANDLERS ---

@bot.event
async def on_ready():
    """
    Event triggered when the bot successfully connects to Discord.
    """
    print(f"✅ Bot logged in as {bot.user}")
    print(f"Bot ID: {bot.user.id}")
    print("------")

    # Sync slash commands with Discord
    try:
        synced = await bot.tree.sync()
        print(f"✅ Synced {len(synced)} command(s)")
    except Exception as e:
        print(f"❌ Failed to sync commands: {e}")


# --- MAIN EXECUTION ---

if __name__ == "__main__":
    # Start Flask in a separate thread
    flask_thread = Thread(target=run_flask)
    flask_thread.daemon = True
    flask_thread.start()

    print("🌐 Web server started on port 8080")
    print("🤖 Starting Discord bot...")

    # Run the bot
    bot.run(DISCORD_BOT_TOKEN)
