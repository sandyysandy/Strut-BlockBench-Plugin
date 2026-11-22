import { prettyName } from '../ts/stage/prettyName';

test('a group name is made readable', () => {
    expect(prettyName('@Bee')).toBe('Bee');
    expect(prettyName('@snow_fox')).toBe('Snow Fox');
    expect(prettyName('SnowFox')).toBe('Snow Fox');
    expect(prettyName('@npc-guard.2')).toBe('Npc Guard 2');
    expect(prettyName('@NPC')).toBe('NPC');
    expect(prettyName('@')).toBe('');
});
