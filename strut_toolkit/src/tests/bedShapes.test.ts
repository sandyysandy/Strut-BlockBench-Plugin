import { bedShapesOf, offeredBedShapes } from '../ts/stage/bedShapes';

test('a bed box becomes a physics box in blocks, centred on the box', () => {
    const [shape] = bedShapesOf([{ min: [-8, 0, -16], max: [8, 16, 32] }]);

    expect(shape.shape).toBe('box');
    expect(shape.p).toEqual([0, 0.5, 0.5]);
    expect(shape.half).toEqual([0.5, 0.5, 1.5]);
    expect(shape.axes).toEqual([[1, 0, 0], [0, 1, 0], [0, 0, 1]]);
});

test('a sheet of no thickness still has some, so it stops a part', () => {
    const [shape] = bedShapesOf([{ min: [0, 5, 0], max: [16, 5, 16] }]);

    expect(shape.half[1]).toBeGreaterThan(0);
});

test('a box that is not three numbers a side is left out', () => {
    expect(bedShapesOf([{ min: [0, 0], max: [1, 1, 1] }, { min: [0, 0, NaN], max: [1, 1, 1] }, { min: [0, 0, 0], max: [16, 16, 16] }])).toHaveLength(1);
});

test('without the link, or with a link that fails, there is no bed', () => {
    expect(offeredBedShapes({})).toEqual([]);
    expect(offeredBedShapes({ pcBedColliders: () => { throw new Error('gone'); } })).toEqual([]);
    expect(offeredBedShapes({ pcBedColliders: () => null })).toEqual([]);
});

test('the bed the link shows is the bed the physics gets', () => {
    expect(offeredBedShapes({ pcBedColliders: () => [{ min: [0, 0, 0], max: [16, 8, 16] }] })).toHaveLength(1);
});

test('a link without the function is read from the bed it has drawn in the viewport', () => {
    class Box3 {
        min = { x: 0, y: 0, z: 0 };
        max = { x: 0, y: 0, z: 0 };
        setFromObject(object: any): this { this.min = object.min; this.max = object.max; return this; }
        isEmpty(): boolean { return false; }
    }
    const mesh = { isMesh: true, min: { x: -8, y: 0, z: -16 }, max: { x: 8, y: 8, z: 16 } };
    const root = { parent: {}, updateMatrixWorld: () => undefined, traverse: (visit: (o: any) => void) => { visit({}); visit(mesh); } };
    const source = { THREE: { Box3 }, Canvas: { scene: { getObjectByName: (name: string) => (name === 'pc_bed_reference' ? root : undefined) } } };
    const [shape] = offeredBedShapes(source);

    expect(offeredBedShapes(source)).toHaveLength(1);
    expect(shape.p).toEqual([0, 0.25, 0]);
    expect(offeredBedShapes({ ...source, Canvas: { scene: { getObjectByName: () => undefined } } })).toEqual([]);
});
