import { shownInEditor } from '../../ts/physics/shown';

describe('shownInEditor', () => {
    it('is true for an element nothing above has hidden', () => {
        const bone = { parent: 'root' };

        expect(shownInEditor({ parent: bone })).toBe(true);
    });

    it('is false for an element that is hidden itself, or under a hidden bone or character', () => {
        const character = { visibility: false, parent: 'root' };
        const bone = { parent: character };

        expect(shownInEditor({ visibility: false, parent: { parent: 'root' } })).toBe(false);
        expect(shownInEditor({ parent: bone })).toBe(false);
    });

    it('is true for nothing at all to look at', () => {
        expect(shownInEditor(undefined)).toBe(true);
    });
});
