import fs from 'fs';
import path from 'path';
import chalk from 'chalk';

// Serialize an untrusted value as a safe YAML double-quoted scalar.
// Prevents frontmatter injection (newlines, colons, ---, quotes) from scraped data.
function yamlStr(value) {
    const escaped = String(value ?? '')
        .replace(/\\/g, '\\\\')
        .replace(/"/g, '\\"')
        .replace(/\r/g, '\\r')
        .replace(/\n/g, '\\n')
        .replace(/\t/g, '\\t');
    return `"${escaped}"`;
}

export async function exportToObsidian(extractedData, channelId, metadata, vaultPath) {
    if (!fs.existsSync(vaultPath)) {
        console.log(chalk.red(`[Error] Obsidian Vault path does not exist: ${vaultPath}`));
        return;
    }

    const folderPath = path.join(vaultPath, 'OmniScraper_Ingest');
    if (!fs.existsSync(folderPath)) {
        fs.mkdirSync(folderPath, { recursive: true });
    }

    const dateStr = new Date().toISOString().split('T')[0];
    const cleanServerName = metadata.serverName.replace(/[<>:"/\\|?*]+/g, '').trim();
    const cleanChannelName = metadata.channelName.replace(/[<>:"/\\|?*]+/g, '').trim();

    for (const item of extractedData) {
        const safeTitle = item.title.replace(/[<>:"/\\|?*]+/g, '').trim();
        const fileName = `[${cleanServerName}] ${safeTitle || channelId}.md`;
        const filePath = path.join(folderPath, fileName);

        let content = `---\n`;
        content += `tags: [discord-scrape, ingestion, raw-data, ${yamlStr(cleanServerName.toLowerCase().replace(/\s+/g, '-'))}]\n`;

        if (item.tags && item.tags.length > 0) {
            content += `forum_tags: [${item.tags.map(yamlStr).join(', ')}]\n`;
        }

        content += `date: ${dateStr}\n`;
        content += `server: ${yamlStr(metadata.serverName)}\n`;
        content += `channel: ${yamlStr(metadata.channelName)}\n`;
        content += `processed: false\n`;
        content += `---\n\n`;
        content += `# ${item.title}\n\n`;
        content += `> Scraped on ${new Date().toLocaleString()} from **${metadata.serverName}** / #${metadata.channelName}\n\n`;

        if (item.messages && item.messages.length > 0) {
            const op = item.messages[0];
            content += `## Original Pitch / Post\n`;
            content += `**${op.author}** [${new Date(op.timestamp).toLocaleString()}]\n`;
            content += `> ${op.content.replace(/\n/g, '\n> ')}\n\n`;
            
            if (item.messages.length > 1) {
                content += `## Community Feedback / Replies\n\n`;
                for (let i = 1; i < item.messages.length; i++) {
                    const msg = item.messages[i];
                    content += `**${msg.author}**:\n${msg.content}\n\n---\n`;
                }
            }
        } else {
            content += `*No text content found in this thread.*\n`;
        }

        fs.writeFileSync(filePath, content);
        console.log(chalk.green(`[Sink: Obsidian] Wrote note: ${fileName}`));

        // Bridge to Data Asset Index (vault-api)
        try {
            const assetPayload = {
                asset_id: `discord-${Date.now()}-${Math.floor(Math.random()*1000)}`,
                path: filePath,
                asset_type: "text",
                tags: ["discord", "ideology", cleanServerName.toLowerCase().replace(/\s+/g, '-')],
                source: "discord",
                rating: "Gut",
                metadata: {
                    title: item.title,
                    server: metadata.serverName,
                    channel: metadata.channelName
                }
            };

            const response = await fetch('http://127.0.0.1:8077/api/v1/assets', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(assetPayload)
            });

            if (response.ok) {
                console.log(chalk.cyan(`[Sink: DAI Gateway] Successfully injected into local SQLite Vault.`));
            } else {
                console.log(chalk.yellow(`[Sink: DAI Gateway] Failed to inject. Gateway might be offline.`));
            }
        } catch (e) {
            console.log(chalk.yellow(`[Sink: DAI Gateway] Could not connect to http://127.0.0.1:8077. Is the python server running?`));
        }
    }
}
