import type { RawTexture } from './binary/model';
import { imageDataUrl } from './stage/textureMatch';

/**
 * What a {@code .strutmodel} opened on its own asks for: the model carries each texture's name and size but not its pixels, so every texture gets the chance to be given an
 * image. A texture left without one is drawn as the magenta and black placeholder, and nothing else ever is
 */

export interface TextureChoice {
    /** The model texture's name */
    readonly name: string;
    /** The image chosen for it, as a data URL, or null when it was skipped */
    readonly image: string | null;
}

/** The form's key for the texture at {@code index} (a name can hold anything, so the key is the position) */
export function fieldKey(index: number): string {
    return `texture_${index}`;
}

/** What one texture is called in the dialog: its name and the UV size the model gives it */
export function fieldLabel(texture: Pick<RawTexture, 'name' | 'uvWidth' | 'uvHeight'>): string {
    return `${texture.name} (UV ${texture.uvWidth} × ${texture.uvHeight})`;
}

/** A form value from a file field: a file, or nothing when none was chosen */
export function fileOf(value: unknown): { name: string; content: string } | null {
    if (!value || typeof value !== 'object')
        return null;

    const file = value as { name?: unknown; content?: unknown };

    return typeof file.content === 'string' && file.content !== '' ? { name: String(file.name ?? ''), content: file.content } : null;
}

/** The images chosen, by the model texture's name: only the textures that got one */
export function chosenImages(choices: readonly TextureChoice[]): Map<string, string> {
    const images = new Map<string, string>();

    for (const choice of choices) {
        if (choice.image)
            images.set(choice.name, choice.image);
    }

    return images;
}

/** What was left without an image, for the note after the model opens */
export function skippedNames(choices: readonly TextureChoice[]): string[] {
    return choices.filter(choice => !choice.image).map(choice => choice.name);
}

/**
 * Asks for an image for each of the model's textures, in one dialog (a field for each, and a Skip that gives none). Resolves with what was chosen: every texture, with its
 * image or null. Closing the dialog is a skip, as the textures can be set later; the model still opens
 */
export function askForTextures(modelName: string, textures: readonly RawTexture[]): Promise<TextureChoice[]> {
    const none = (): TextureChoice[] => textures.map(texture => ({ name: texture.name, image: null }));

    if (textures.length === 0)
        return Promise.resolve([]);

    return new Promise(resolve => {
        const form: Record<string, any> = {};

        textures.forEach((texture, index) => {
            form[fieldKey(index)] = {
                label: fieldLabel(texture),
                type: 'file',
                return_as: 'file',
                readtype: 'image',
                extensions: ['png', 'jpg', 'jpeg', 'webp'],
                resource_id: 'strut_texture',
                filetype: 'Image',
            };
        });

        let done = false;
        const finish = (choose: boolean, result?: Record<string, unknown>): void => {
            if (done)
                return;

            done = true;

            if (!choose || !result) {
                resolve(none());

                return;
            }

            void Promise.all(textures.map(async (texture, index) => {
                const file = fileOf(result[fieldKey(index)]);

                return { name: texture.name, image: file ? await imageDataUrl(file.content) : null };
            })).then(resolve);
        };

        const dialog = new (Dialog as any)({
            id: 'strut_model_textures',
            title: `Textures of ${modelName}`,
            width: 560,
            lines: [`<p>${textures.length === 1 ? 'This model uses one texture' : `This model uses ${textures.length} textures`}, and the model file has no pixels in it. Choose the image for each; one you skip is drawn as a magenta and black placeholder.</p>`],
            form,
            buttons: ['Open with these', 'Skip (placeholders)'],
            confirmIndex: 0,
            cancelIndex: 1,
            onConfirm(result: Record<string, unknown>) {
                finish(true, result);
            },
            onCancel() {
                finish(false);
            },
            onButton(button: number) {
                if (button === 1)
                    finish(false);
            },
        });

        dialog.show();
    });
}
