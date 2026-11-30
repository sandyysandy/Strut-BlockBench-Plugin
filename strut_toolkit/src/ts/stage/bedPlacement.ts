/**
 * Where the game's bed is, in the frame of the character being animated. Pure maths (no Blockbench): {@link placeBed} answers with one 4x4 matrix for each piece of bed to draw, from the
 * bed's own frame (see {@code bedModel.ts}: the middle of the foot block is the origin, the head end toward -Z, 16 pixels to a block) to the character's model frame, in pixels
 * <p>
 * Two things are placed, both as the game does it (the game mod's own code):
 * <ul>
 * <li>A scene on a bed ({@code Utils.getBedScenePositions}): the character's origin is the middle of the foot block moved {@code 1 - offset} blocks back toward the foot end, and
 * she faces the way the bed points (toward its head, which is her -Z). A double bed's scene is on the line between the two beds, so the two halves are half a block either side
 * <li>A girl asleep ({@code GirlEntity.sleep}): she is put in the middle of the head block (the left bed's, for a girl who needs a double), half a block above the block's bottom.
 * What is drawn from there depends on who sleeps: a mob (a settler or wild girl) is drawn as a vanilla sleeper is, slid back along the bed by her eye height less a tenth and laid on
 * her back (Strut's {@code StrutEntityRenderer.applyRotations}), so her clip is made standing; a morphed player is only turned to the bed ({@code StrutPlayerRenderer}, with the
 * body's {@code sleepRotation} off) and her clip lies her down itself, at the height of a vanilla sleeper, 0.6875
 * </ul>
 */

/** A rigid 4x4 matrix, row by row */
export type Mat = readonly number[];

export type BedKind = 'single' | 'double';
export type BedUse = 'scene' | 'sleep';
export type Sleeper = 'mob' | 'player';
export type Side = 'left' | 'right';

export interface BedSettings {
    kind: BedKind;
    use: BedUse;
    /** A scene on a bed: its {@code bed_alignment_offset}, in blocks */
    offset: number;
    /** Sleeping: a settler or wild girl, or a morphed player */
    sleeper: Sleeper;
    /** A mob's hitbox height in blocks, from which her eye height is worked out (0.85 of it) */
    height: number;
    /** Sleeping in a double bed: which half she lies in */
    side: Side;
}

export const DEFAULT_BED: BedSettings = { kind: 'single', use: 'scene', offset: 0, sleeper: 'mob', height: 1.8, side: 'left' };

export type BedBoneName = 'singleBed' | 'doubleBedL' | 'doubleBedR';

export interface BedPiece {
    bone: BedBoneName;
    /** The bed's frame to the character's model frame, in pixels */
    matrix: Mat;
}

const PIXELS_PER_BLOCK = 16;

export function multiply(a: Mat, b: Mat): Mat {
    const out = new Array<number>(16).fill(0);

    for (let row = 0; row < 4; row++) {
        for (let column = 0; column < 4; column++) {
            let sum = 0;

            for (let k = 0; k < 4; k++)
                sum += a[row * 4 + k] * b[k * 4 + column];

            out[row * 4 + column] = sum;
        }
    }

    return out;
}

export function translation(x: number, y: number, z: number): Mat {
    return [1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z, 0, 0, 0, 1];
}

/** A turn about +Y by {@code degrees}, as Minecraft's {@code RotationAxis.POSITIVE_Y} does: x' = x cos + z sin, z' = -x sin + z cos */
export function rotationY(degrees: number): Mat {
    const a = degrees * Math.PI / 180;
    const c = Math.cos(a);
    const s = Math.sin(a);

    return [c, 0, s, 0, 0, 1, 0, 0, -s, 0, c, 0, 0, 0, 0, 1];
}

/** A turn about +Z by {@code degrees}: x' = x cos - y sin, y' = x sin + y cos */
export function rotationZ(degrees: number): Mat {
    const a = degrees * Math.PI / 180;
    const c = Math.cos(a);
    const s = Math.sin(a);

    return [c, -s, 0, 0, s, c, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
}

/** The inverse of a matrix that is only a turn and a move */
export function inverseRigid(m: Mat): Mat {
    const r = [m[0], m[4], m[8], m[1], m[5], m[9], m[2], m[6], m[10]];
    const t = [m[3], m[7], m[11]];

    return [
        r[0], r[1], r[2], -(r[0] * t[0] + r[1] * t[1] + r[2] * t[2]),
        r[3], r[4], r[5], -(r[3] * t[0] + r[4] * t[1] + r[5] * t[2]),
        r[6], r[7], r[8], -(r[6] * t[0] + r[7] * t[1] + r[8] * t[2]),
        0, 0, 0, 1,
    ];
}

export function applyPoint(m: Mat, p: readonly [number, number, number]): [number, number, number] {
    return [m[0] * p[0] + m[1] * p[1] + m[2] * p[2] + m[3], m[4] * p[0] + m[5] * p[1] + m[6] * p[2] + m[7], m[8] * p[0] + m[9] * p[1] + m[10] * p[2] + m[11]];
}

export function applyDirection(m: Mat, v: readonly [number, number, number]): [number, number, number] {
    return [m[0] * v[0] + m[1] * v[1] + m[2] * v[2], m[4] * v[0] + m[5] * v[1] + m[6] * v[2], m[8] * v[0] + m[9] * v[1] + m[10] * v[2]];
}

/** A matrix with its move scaled from blocks to pixels */
function inPixels(m: Mat): Mat {
    return [m[0], m[1], m[2], m[3] * PIXELS_PER_BLOCK, m[4], m[5], m[6], m[7] * PIXELS_PER_BLOCK, m[8], m[9], m[10], m[11] * PIXELS_PER_BLOCK, 0, 0, 0, 1];
}

/** How far a mob is slid back along the bed: her eye height (0.85 of her hitbox) less a tenth, as vanilla slides a sleeper */
export function mobSlide(height: number): number {
    return height * 0.85 - 0.1;
}

/**
 * The pieces of bed to draw, each with the matrix that puts it where the game has it
 * <p>
 * The sleeping case is worked out with the bed facing south (+Z) and the character's pose stack written as the renderer writes it; the bed's own direction cancels, so the answer
 * is the same for every direction
 */
export function placeBed(settings: BedSettings): BedPiece[] {
    const double = settings.kind === 'double';

    if (settings.use === 'scene') {
        // she faces -Z, the way the bed points; its foot block's middle is 1 - offset blocks in front of her
        const forward = -(1 - settings.offset);

        return double
            ? [{ bone: 'doubleBedL', matrix: inPixels(translation(-0.5, 0, forward)) }, { bone: 'doubleBedR', matrix: inPixels(translation(0.5, 0, forward)) }]
            : [{ bone: 'singleBed', matrix: inPixels(translation(0, 0, forward)) }];
    }

    const mob = settings.sleeper === 'mob';
    // the height of her origin above the bottom of the bed block
    const above = mob ? 0.5 : 0.6875;
    const slide = mob ? mobSlide(settings.height) : 0;
    // the character, in the world: moved back along the bed (south is +Z, so back is -Z), then turned to the bed and laid down (a mob), or only turned to face it (a player)
    const character = mob
        ? multiply(multiply(multiply(translation(0, 0, -slide), rotationY(90)), rotationZ(90)), rotationY(270))
        : rotationY(180);
    const toCharacter = inverseRigid(inPixels(character));
    // a bed's frame in the world around the character: its head toward +Z (turned half way round from the -Z it is made with), its foot block's middle one block behind the head block
    const bed = (x: number): Mat => multiply(inPixels(translation(x, -above, -1)), inPixels(rotationY(180)));
    const piece = (bone: BedBoneName, x: number): BedPiece => ({ bone, matrix: multiply(toCharacter, bed(x)) });

    if (!double)
        return [piece('singleBed', 0)];

    // she lies in one half; the other is a block to the side (the right of a bed facing south is -X)
    return settings.side === 'left'
        ? [piece('doubleBedL', 0), piece('doubleBedR', -1)]
        : [piece('doubleBedR', 0), piece('doubleBedL', 1)];
}
