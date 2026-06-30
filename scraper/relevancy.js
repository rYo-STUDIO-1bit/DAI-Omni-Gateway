import { GoogleGenerativeAI } from '@google/generative-ai';
import dotenv from 'dotenv';
import chalk from 'chalk';

dotenv.config();

// Default to checking if key exists
const genAI = new GoogleGenerativeAI(process.env.GEMINI_API_KEY || 'MISSING_KEY');

export async function isThreadRelevant(title, opContent) {
    if (!process.env.GEMINI_API_KEY) {
        console.log(chalk.yellow('[Relevancy] GEMINI_API_KEY missing. Skipping AI filter and accepting all threads.'));
        return true;
    }

    try {
        const model = genAI.getGenerativeModel({ model: "gemini-2.5-flash" });
        const prompt = `
You are an AI data ingestion filter for a 2nd Brain system. Your goal is to score Discord forum threads based on their value.

We are looking for:
- High-level project ideas
- Automation strategies or workflows
- Deep ideologies or conceptual discussions
- Coding, UI/UX, or technical architectures
- Valuable community resources or insights

We want to filter OUT:
- Casual greetings (e.g. "hi guys", "good morning")
- Support questions with no broader value (e.g. "how do I install this plugin?")
- Spam or completely irrelevant chatter.

Thread Title: "${title}"
Original Post Content:
"""
${opContent}
"""

Evaluate the content. Return ONLY the word "RELEVANT" if it meets the criteria, or "GARBAGE" if it does not.
`;

        const result = await model.generateContent(prompt);
        const text = result.response.text().trim().toUpperCase();

        if (text.includes('RELEVANT')) {
            return true;
        } else {
            return false;
        }
    } catch (error) {
        console.error(chalk.red('[Relevancy Error] Failed to ping Gemini. Assuming relevant to be safe.', error.message));
        return true; 
    }
}
