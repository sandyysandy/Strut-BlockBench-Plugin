import { chosenImages, fieldKey, fieldLabel, fileOf, skippedNames } from '../ts/modelTextures';

describe('a .strutmodel opened on its own asks for its textures', () => {
    test('each texture is a field of its own, labelled with its name and UV size', () => {
        expect(fieldKey(0)).not.toBe(fieldKey(1));
        expect(fieldLabel({ name: 'bee', uvWidth: 64, uvHeight: 32 })).toBe('bee (UV 64 × 32)');
    });

    test('a file field gives a file, or nothing when none was chosen', () => {
        expect(fileOf({ name: 'bee.png', content: 'data:image/png;base64,AAAA' })).toEqual({ name: 'bee.png', content: 'data:image/png;base64,AAAA' });
        expect(fileOf(null)).toBeNull();
        expect(fileOf('')).toBeNull();
        expect(fileOf({ name: 'bee.png', content: '' })).toBeNull();
    });

    test('only the textures that got an image have one; the rest are the placeholder', () => {
        const choices = [{ name: 'a', image: 'data:a' }, { name: 'b', image: null }, { name: 'c', image: 'data:c' }];

        expect([...chosenImages(choices).entries()]).toEqual([['a', 'data:a'], ['c', 'data:c']]);
        expect(skippedNames(choices)).toEqual(['b']);
        expect(chosenImages([{ name: 'a', image: null }]).size).toBe(0);
    });
});
