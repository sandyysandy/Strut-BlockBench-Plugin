import { Placed } from '../physics/solvers';

/**
 * The game's bed as the physics sees it. The bed is drawn by the Pack Creator's link (it is the game's, not Strut's), which offers what it is showing as boxes in the
 * world in Blockbench units (pixels, 16 to a block): {@code globalThis.pcBedColliders()}. The preview of a scene pushes the parts that collide with {@code world} out of them
 */
export interface BedBox { readonly min: readonly number[]; readonly max: readonly number[] }

const BLOCK = 16;
/** No box is thinner than this (blocks), so a pillow drawn as a sheet still stops a part */
const THINNEST = 0.002;

/** The boxes as physics shapes (blocks); a box that is not three numbers a side is left out */
export function bedShapesOf(boxes: readonly BedBox[]): Placed[] {
    return boxes.filter(box => box?.min?.length === 3 && box?.max?.length === 3 && [...box.min, ...box.max].every(Number.isFinite)).map((box): Placed => {
        const centre = [0, 1, 2].map(a => (box.min[a] + box.max[a]) / 2 / BLOCK) as [number, number, number];
        const half = [0, 1, 2].map(a => Math.max(THINNEST, Math.abs(box.max[a] - box.min[a]) / 2 / BLOCK)) as [number, number, number];

        return { shape: 'box', p: centre, q: [0, 0, 0], radius: 0, half, axes: [[1, 0, 0], [0, 1, 0], [0, 0, 1]] };
    });
}

/** The name the link gives the group that holds the bed it draws in the viewport */
const BED_OBJECT = 'pc_bed_reference';

/** The boxes of the bed the link has drawn in the viewport, read off the drawing itself: one for each piece, as the space it takes in the world */
function drawnBedBoxes(source: any): BedBox[] {
    const root = source.Canvas?.scene?.getObjectByName?.(BED_OBJECT);
    const THREE = source.THREE;

    if (!root || !root.parent || !THREE?.Box3) return [];

    const boxes: BedBox[] = [];

    root.updateMatrixWorld?.(true);
    root.traverse?.((object: any) => {
        if (!object.isMesh) return;

        const box = new THREE.Box3().setFromObject(object);

        if (!box.isEmpty()) boxes.push({ min: [box.min.x, box.min.y, box.min.z], max: [box.max.x, box.max.y, box.max.z] });
    });

    return boxes;
}

/**
 * What the link is showing now, as shapes: the boxes it offers, or else the bed it has drawn (so a link that is not the newest still works); none when the bed is hidden, the link is
 * not there, or it fails
 */
export function offeredBedShapes(source: any = globalThis): Placed[] {
    try {
        const offered = source.pcBedColliders;
        const boxes: readonly BedBox[] = typeof offered === 'function' ? offered() ?? [] : drawnBedBoxes(source);

        return bedShapesOf(boxes);
    }
    catch {
        return [];
    }
}
