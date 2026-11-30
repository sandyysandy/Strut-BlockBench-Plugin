import { applyDirection, applyPoint, DEFAULT_BED, mobSlide, multiply, placeBed, rotationY, rotationZ, translation } from '../ts/stage/bedPlacement';

const near = (actual: readonly number[], expected: readonly number[]): void => {
    expect(actual).toHaveLength(expected.length);
    actual.forEach((value, i) => expect(value).toBeCloseTo(expected[i], 5));
};

test('a scene on a single bed has its foot block 1 - offset blocks in front of the character', () => {
    const [bed] = placeBed({ ...DEFAULT_BED, kind: 'single', use: 'scene', offset: 0 });

    expect(bed.bone).toBe('singleBed');
    near(applyPoint(bed.matrix, [0, 0, 0]), [0, 0, -16]);

    const nudged = placeBed({ ...DEFAULT_BED, use: 'scene', offset: 0.25 })[0];

    near(applyPoint(nudged.matrix, [0, 0, 0]), [0, 0, -12]);
});

test('a scene on a double bed is on the line between the two halves', () => {
    const pieces = placeBed({ ...DEFAULT_BED, kind: 'double', use: 'scene', offset: 0 });

    expect(pieces.map(p => p.bone)).toEqual(['doubleBedL', 'doubleBedR']);
    near(applyPoint(pieces[0].matrix, [0, 0, 0]), [-8, 0, -16]);
    near(applyPoint(pieces[1].matrix, [0, 0, 0]), [8, 0, -16]);
});

test('a mob asleep is laid on her back along the bed: its head end is her up, and the top of the bed is behind her', () => {
    const [bed] = placeBed({ ...DEFAULT_BED, use: 'sleep', sleeper: 'mob' });

    // the bed is made with its head toward -Z and its top toward +Y
    near(applyDirection(bed.matrix, [0, 0, -1]), [0, 1, 0]);
    near(applyDirection(bed.matrix, [0, 1, 0]), [0, 0, -1]);
});

test('what the model frame says, said again in the world, is where the game puts the bed', () => {
    const settings = { ...DEFAULT_BED, use: 'sleep' as const, sleeper: 'mob' as const, height: 1.8 };
    const [bed] = placeBed(settings);
    const slide = mobSlide(settings.height);
    const character = multiply(multiply(multiply(translation(0, 0, -slide * 16), rotationY(90)), rotationZ(90)), rotationY(270));
    // the middle of the foot block's top, in the bed's frame, seen from the model, then put in the world
    const world = applyPoint(character, applyPoint(bed.matrix, [0, 8.5, 0]));

    // one block behind the head block (south is the way the bed points), 0.5 below her origin, and its top at 8.5 / 16
    near(world, [0, 8.5 - 8, -16]);
});

test('a mob slides back by her eye height less a tenth', () => {
    expect(mobSlide(1.8)).toBeCloseTo(1.43, 5);
    expect(mobSlide(1)).toBeCloseTo(0.75, 5);
});

test('a morphed player is only turned to the bed, at the height of a vanilla sleeper', () => {
    const [bed] = placeBed({ ...DEFAULT_BED, use: 'sleep', sleeper: 'player' });

    // her front (-Z) is toward the head, and up is up
    near(applyDirection(bed.matrix, [0, 0, -1]), [0, 0, -1]);
    near(applyDirection(bed.matrix, [0, 1, 0]), [0, 1, 0]);
    // the foot block's middle is a block behind the head block she lies on, and the bed is 0.6875 below her
    near(applyPoint(bed.matrix, [0, 0, 0]), [0, -11, 16]);
});

test('sleeping in a double bed puts the other half a block to the side', () => {
    const left = placeBed({ ...DEFAULT_BED, kind: 'double', use: 'sleep', sleeper: 'player', side: 'left' });
    const right = placeBed({ ...DEFAULT_BED, kind: 'double', use: 'sleep', sleeper: 'player', side: 'right' });

    expect(left.map(p => p.bone)).toEqual(['doubleBedL', 'doubleBedR']);
    expect(right.map(p => p.bone)).toEqual(['doubleBedR', 'doubleBedL']);

    // she faces the head of the bed, so the bed's other half is on her right (+X) when she lies in the left half
    near(applyPoint(left[1].matrix, [0, 0, 0]), [16, -11, 16]);
    near(applyPoint(right[1].matrix, [0, 0, 0]), [-16, -11, 16]);
});
