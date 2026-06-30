import puppeteer from 'puppeteer';
import dotenv from 'dotenv';
import chalk from 'chalk';
import fs from 'fs';
import path from 'path';
import { exportToObsidian } from './sinks/obsidian.js';
import { isThreadRelevant } from './relevancy.js';

dotenv.config();

const CHANNELS_FILE = './channels.json';
const REGISTRY_FILE = './registry.json';
const OBSIDIAN_VAULT_PATH = process.env.OBSIDIAN_VAULT_PATH || 'F:\\Coding\\2nd Brain Brain';
const CHROME_PROFILE_PATH = process.env.CHROME_PROFILE_PATH || 'C:\\Users\\René\\AppData\\Local\\Google\\Chrome\\User Data'; 
const CHROME_EXECUTABLE_PATH = process.env.CHROME_EXECUTABLE_PATH || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';

const MAX_THREADS_TO_SCRAPE = 10; 

function getTargetChannels() {
    if (fs.existsSync(CHANNELS_FILE)) {
        return JSON.parse(fs.readFileSync(CHANNELS_FILE, 'utf-8'));
    }
    return [];
}

function loadRegistry() {
    if (fs.existsSync(REGISTRY_FILE)) {
        return JSON.parse(fs.readFileSync(REGISTRY_FILE, 'utf-8'));
    }
    return []; // Array of scraped thread titles/identifiers
}

function saveToRegistry(title) {
    const registry = loadRegistry();
    if (!registry.includes(title)) {
        registry.push(title);
        fs.writeFileSync(REGISTRY_FILE, JSON.stringify(registry, null, 2));
    }
}

async function delay(ms) {
    return new Promise(resolve => setTimeout(resolve, ms));
}

// Grabs the server and channel name from the page title
async function getChannelMetadata(page) {
    return await page.evaluate(() => {
        const titleParts = document.title.split(' - ');
        if (titleParts.length >= 3) {
            return {
                channelName: titleParts[0].replace(/[@#]/g, '').trim(),
                serverName: titleParts[1].trim()
            };
        }
        return { channelName: 'Unknown_Channel', serverName: 'Unknown_Server' };
    });
}

async function extractMessagesFromCurrentView(page) {
    return await page.evaluate(() => {
        const messageNodes = document.querySelectorAll('li[class^="messageListItem_"]');
        const extracted = [];
        messageNodes.forEach(node => {
            const contentNode = node.querySelector('div[id^="message-content-"]');
            const authorNode = node.querySelector('span[class^="username_"]');
            const timeNode = node.querySelector('time');
            if (contentNode) {
                extracted.push({
                    author: authorNode ? authorNode.innerText : 'Unknown',
                    content: contentNode.innerText,
                    timestamp: timeNode ? timeNode.getAttribute('datetime') : new Date().toISOString(),
                });
            }
        });
        return extracted;
    });
}

async function scrapeDiscordChannel(page, channelId) {
    console.log(chalk.blue(`\n[Pointer] Navigating to channel ID: ${channelId}...`));
    await page.goto(`https://discord.com/channels/@me/${channelId}`, { waitUntil: 'networkidle2' });
    
    let isForum = false;
    try {
        await page.waitForSelector('li[class^="messageListItem_"], div[class*="mainCard_"]', { timeout: 15000 });
        isForum = await page.$('div[class*="mainCard_"]') !== null;
    } catch (e) {
        console.log(chalk.yellow(`[Warning] No content found for channel ${channelId}. Might be locked or empty.`));
        return { metadata: { channelName: 'Locked', serverName: 'Unknown' }, data: [] };
    }
    
    // Extract Metadata
    const metadata = await getChannelMetadata(page);
    console.log(chalk.yellow(`[Context] Server: ${metadata.serverName} | Channel: ${metadata.channelName}`));

    if (isForum) {
        console.log(chalk.magenta(`[Deep Scrape] Forum detected! Extracting threads...`));
        const allThreadsData = [];
        
        const threadElements = await page.$$('div[class*="mainCard_"]');
        const threadCount = Math.min(threadElements.length, MAX_THREADS_TO_SCRAPE);
        
        for (let i = 0; i < threadCount; i++) {
            const currentCards = await page.$$('div[class*="mainCard_"]');
            if (!currentCards[i]) continue;
            
            const card = currentCards[i];
            const threadInfo = await page.evaluate(el => {
                const titleNode = el.querySelector('h3');
                const tagNodes = el.querySelectorAll('div[class*="tag_"]');
                return {
                    title: titleNode ? titleNode.innerText : 'Untitled Thread',
                    tags: Array.from(tagNodes).map(t => t.innerText)
                };
            }, card);

            // Memory Check
            const registry = loadRegistry();
            if (registry.includes(threadInfo.title)) {
                console.log(chalk.gray(` -> Skipping Thread (Already Scraped): ${threadInfo.title}`));
                continue;
            }

            console.log(chalk.cyan(` -> Accessing Thread: ${threadInfo.title}`));
            await card.click();
            await delay(3000); 
            
            await page.evaluate(() => {
                const scrollers = document.querySelectorAll('div[class^="scroller_"]');
                if (scrollers.length > 1) scrollers[scrollers.length - 1].scrollBy(0, -2000); 
            });
            await delay(1000);

            const messages = await extractMessagesFromCurrentView(page);
            if (messages.length > 0) {
                // AI Relevancy Check
                const opContent = messages[0].content;
                console.log(chalk.gray(`    [AI Filter] Evaluating relevance...`));
                const isRelevant = await isThreadRelevant(threadInfo.title, opContent);

                if (isRelevant) {
                    console.log(chalk.green(`    [AI Filter] Relevant! Adding to memory.`));
                    allThreadsData.push({
                        isThread: true,
                        title: threadInfo.title,
                        tags: threadInfo.tags,
                        messages: messages
                    });
                    saveToRegistry(threadInfo.title);
                } else {
                    console.log(chalk.yellow(`    [AI Filter] Discarded as Garbage/Irrelevant.`));
                }
            }

            await page.keyboard.press('Escape');
            await delay(1000);
        }
        return { metadata, data: allThreadsData };
    } else {
        console.log(chalk.green(`[Scrape] Regular chat channel detected. Extracting messages...`));
        for (let i = 0; i < 3; i++) {
            await page.evaluate(() => {
                const scroller = document.querySelector('div[class^="scroller_"]');
                if (scroller) scroller.scrollBy(0, -2000);
            });
            await delay(1000);
        }
        
        const messages = await extractMessagesFromCurrentView(page);
        return { metadata, data: [{ isThread: false, title: `Chat History`, messages }] };
    }
}

async function run() {
    console.log(chalk.magenta('=== Omni-Scraper V2 (Deep Extraction) ==='));
    const channels = getTargetChannels();
    console.log(chalk.gray(`Loaded ${channels.length} targets from channels.json`));
    console.log(chalk.yellow('\n[NOTE] MAKE SURE DEFAULT CHROME IS FULLY CLOSED BEFORE RUNNING!\n'));

    const browser = await puppeteer.launch({ 
        headless: false, 
        executablePath: CHROME_EXECUTABLE_PATH,
        userDataDir: CHROME_PROFILE_PATH,
        args: ['--no-sandbox', '--disable-setuid-sandbox']
    });

    const page = await browser.newPage();
    
    for (const channelId of channels) {
        const { metadata, data } = await scrapeDiscordChannel(page, channelId);
        
        if (data.length > 0) {
            await exportToObsidian(data, channelId, metadata, OBSIDIAN_VAULT_PATH);
            
            if (!fs.existsSync('./data')) fs.mkdirSync('./data');
            fs.writeFileSync(`./data/${channelId}.json`, JSON.stringify({ metadata, data }, null, 2));
        }
    }

    console.log(chalk.magenta('\n=== Deep Scraping Complete ==='));
    await browser.close();
}

run().catch(err => {
    console.error(chalk.red('Fatal Error:', err));
});
