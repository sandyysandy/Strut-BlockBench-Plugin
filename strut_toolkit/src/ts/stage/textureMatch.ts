/**
 * Which image is the texture of which model texture: by name first (the file {@code eve.png} for the model's texture {@code eve}, with a path or the extension
 * left off either way), and a model with one texture given one image takes it whatever it is called. What is left over is reported, never guessed
 */

export interface ImageFile {
    readonly name: string;
    /** The image as a data URL */
    readonly content: string;
}

export interface TextureMatch {
    /** By the model texture's name */
    readonly images: ReadonlyMap<string, string>;
    /** Model textures that got no image: they are drawn as the placeholder */
    readonly missing: readonly string[];
    /** Images that no texture of the model asked for */
    readonly unused: readonly string[];
}

/** The last part of a path, lower case, with the extension cut off */
function stem(name: string): string {
    const last = name.split('\\').join('/').split('/').pop() ?? name;
    const dot = last.lastIndexOf('.');

    return (dot > 0 ? last.slice(0, dot) : last).toLowerCase();
}

export function matchTextures(textureNames: readonly string[], files: readonly ImageFile[]): TextureMatch {
    const images = new Map<string, string>();
    const taken = new Set<ImageFile>();

    for (const texture of textureNames) {
        const wanted = stem(texture);
        const found = files.find(file => !taken.has(file) && stem(file.name) === wanted);

        if (found) {
            images.set(texture, found.content);
            taken.add(found);
        }
    }

    // one texture and one image: that image is it
    const left = textureNames.filter(texture => !images.has(texture));
    const spare = files.filter(file => !taken.has(file));

    if (left.length === 1 && spare.length === 1 && textureNames.length === 1) {
        images.set(left[0], spare[0].content);
        taken.add(spare[0]);
    }

    return {
        images,
        missing: textureNames.filter(texture => !images.has(texture)),
        unused: files.filter(file => !taken.has(file)).map(file => file.name),
    };
}

/**
 * An image as a data URL, whatever Blockbench gave for it. Reading an image on the desktop gives its file path (or a file URL), not its pixels: a texture made from that is
 * saved with the path as its source, and the scene opens without it where the file is not (or no longer) there. A data URL is kept in the project itself
 */
export async function imageDataUrl(content: string): Promise<string> {
    if (content.startsWith('data:') || content === '')
        return content;

    const bytes = await readBytes(content);

    if (!bytes)
        return content;

    let binary = '';

    for (let at = 0; at < bytes.length; at += 0x8000)
        binary += String.fromCharCode(...bytes.subarray(at, at + 0x8000));

    const lower = content.toLowerCase();
    const type = lower.endsWith('.jpg') || lower.endsWith('.jpeg') ? 'image/jpeg' : 'image/png';

    return `data:${type};base64,${btoa(binary)}`;
}

async function readBytes(source: string): Promise<Uint8Array | null> {
    const path = source.startsWith('file://') ? decodeURI(source.slice(source.startsWith('file:///') ? 8 : 7)) : source;

    try {
        // the desktop app: the file itself
        const fs = (globalThis as any).require?.('fs');

        if (fs && fs.existsSync(path))
            return new Uint8Array(fs.readFileSync(path));
    }
    catch {
        // not the desktop app, or not readable that way
    }

    try {
        const response = await fetch(source);

        return response.ok ? new Uint8Array(await response.arrayBuffer()) : null;
    }
    catch {
        return null;
    }
}
