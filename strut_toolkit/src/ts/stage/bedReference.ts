/* eslint-disable @typescript-eslint/no-explicit-any */
import { PROPERTY_BED, STRUT_MODEL_ID, STRUT_WORKSPACE_ID } from '../constants';
import { BED_BONES, BedBone } from './bedModel';
import { BedKind, BedSettings, BedUse, DEFAULT_BED, mobSlide, placeBed, Side, Sleeper } from './bedPlacement';
import { metaOrNew, readMeta, writeMeta } from './stageProject';

/**
 * The bed reference: the game's own bed drawn in the viewport where the game puts it, so a scene on a bed or a sleeping clip can be made against the real thing and the character put where
 * she has to be. It is only a reference: it is not part of the model, not exported and not saved into any file but the project's own settings for it (which kind of bed, what for)
 * <p>
 * What is shown is worked out in {@code bedPlacement.ts}, from the game's code; the shape is the game's model ({@code bedModel.ts}) drawn in plain colours. A scene's bed offset is the
 * scene's own setting ({@code bed_alignment_offset}), so in Strut Scenes the offset is read from it and written back to it: the layout carries what was looked at
 */

export interface BedState extends BedSettings {
    on: boolean;
    /** 0.15 to 1 */
    opacity: number;
}

const DEFAULT_STATE: BedState = { ...DEFAULT_BED, on: false, opacity: 0.6 };
const GROUP_NAME = 'strut_bed_reference';

const COLOURS = { frame: 0x7a5530, mattress: 0xd8c8a0, sheets: 0xb03030, pillow: 0xf2f2f2 };

// ===============================================================
// What is saved with the project
// ===============================================================

function clamp(value: number, low: number, high: number): number {
    return Math.min(high, Math.max(low, value));
}

function number(value: unknown, fallback: number): number {
    return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}

/** The bed settings of the open project, as it saved them, completed with the defaults */
export function readBed(): BedState {
    let saved: any = {};

    try {
        const text = String((globalThis as any).Project?.[PROPERTY_BED] ?? '');

        saved = text === '' ? {} : JSON.parse(text);
    }
    catch {
        saved = {};
    }

    const kind: BedKind = saved.kind === 'double' ? 'double' : 'single';
    const use: BedUse = saved.use === 'sleep' ? 'sleep' : saved.use === 'scene' ? 'scene' : DEFAULT_STATE.use;
    const sleeper: Sleeper = saved.sleeper === 'player' ? 'player' : 'mob';
    const side: Side = saved.side === 'right' ? 'right' : 'left';

    return {
        on: saved.on === true,
        kind,
        use,
        sleeper,
        side,
        offset: number(saved.offset, 0),
        height: clamp(number(saved.height, DEFAULT_STATE.height), 0.3, 4),
        opacity: clamp(number(saved.opacity, DEFAULT_STATE.opacity), 0.15, 1),
    };
}

export function writeBed(state: BedState): void {
    if ((globalThis as any).Project)
        (globalThis as any).Project[PROPERTY_BED] = JSON.stringify(state);
}

/** Whether the open project is a scene, and what it says about its bed */
function sceneSettings(): { kind: string; offset: number } | null {
    if ((globalThis as any).Format?.id !== STRUT_WORKSPACE_ID)
        return null;

    const settings = readMeta()?.settings as Record<string, unknown> | undefined;

    return { kind: typeof settings?.type === 'string' ? settings.type : '', offset: number(settings?.bed_alignment_offset, 0) };
}

/** What to show now: in a scene the offset is the scene's own (and a scene made for a bed starts on a scene's bed) */
export function currentBed(): BedState {
    const state = readBed();
    const scene = sceneSettings();

    if (scene) {
        state.offset = scene.offset;

        // a scene that has not been given a choice yet is a scene on a bed
        if (String((globalThis as any).Project?.[PROPERTY_BED] ?? '') === '')
            state.use = 'scene';
    }
    else if (String((globalThis as any).Project?.[PROPERTY_BED] ?? '') === '') {
        // a single model's animations are the everyday ones: the bed is there for the sleeping clip
        state.use = 'sleep';
    }

    return state;
}

/** A change from the panel: the offset goes to the scene's settings, the rest to the project */
function save(state: BedState): void {
    if (sceneSettings()) {
        const meta = metaOrNew('', '');
        const settings = { ...(meta.settings ?? {}) } as Record<string, unknown>;

        if (state.offset === 0)
            delete settings.bed_alignment_offset;
        else
            settings.bed_alignment_offset = Math.round(state.offset * 1000) / 1000;

        meta.settings = settings;
        writeMeta(meta);
    }

    writeBed(state);
}

// ===============================================================
// The bed in the viewport
// ===============================================================

let root: any = null;
let templates: Map<string, any> | null = null;
let materials: any[] = [];
let shown = '';
let timer: ReturnType<typeof setInterval> | null = null;

function colourOf(chain: string, cube: number): number {
    const name = chain.toLowerCase();

    if (name.includes('sheets'))
        return COLOURS.sheets;

    if (name.includes('pillow'))
        return COLOURS.pillow;

    if (name.includes('legs') || name.includes('headrest') || name.includes('bone') || name.includes('support'))
        return COLOURS.frame;

    // the bed itself: the first cube of each is the base, the rest its boards
    return cube === 0 ? COLOURS.mattress : COLOURS.frame;
}

/** One bone of the bed, and everything under it, as a three.js group */
function buildBone(bones: readonly BedBone[], index: number, parentPivot: readonly number[], chain: string): any {
    const THREE_ = (globalThis as any).THREE;
    const bone = bones[index];
    const group = new THREE_.Group();
    const path = `${chain}/${bone.name}`;

    group.name = bone.name;
    group.position.set(bone.pivot[0] - parentPivot[0], bone.pivot[1] - parentPivot[1], bone.pivot[2] - parentPivot[2]);
    group.rotation.order = 'ZYX';
    group.rotation.set(bone.rotation[0] * Math.PI / 180, bone.rotation[1] * Math.PI / 180, bone.rotation[2] * Math.PI / 180);

    bone.cubes.forEach((cube, i) => {
        const size = [cube.to[0] - cube.from[0], cube.to[1] - cube.from[1], cube.to[2] - cube.from[2]];
        const geometry = new THREE_.BoxGeometry(size[0], size[1], size[2]);

        geometry.translate((cube.from[0] + cube.to[0]) / 2 - cube.origin[0], (cube.from[1] + cube.to[1]) / 2 - cube.origin[1], (cube.from[2] + cube.to[2]) / 2 - cube.origin[2]);

        const material = new THREE_.MeshBasicMaterial({ color: colourOf(path, i), transparent: true, opacity: 0.6 });
        const edges = new THREE_.LineSegments(new THREE_.EdgesGeometry(geometry), new THREE_.LineBasicMaterial({ color: 0x1a1a1a, transparent: true, opacity: 0.6 }));
        const piece = new THREE_.Group();

        materials.push(material, edges.material);
        piece.position.set(cube.origin[0] - bone.pivot[0], cube.origin[1] - bone.pivot[1], cube.origin[2] - bone.pivot[2]);
        piece.rotation.order = 'ZYX';
        piece.rotation.set(cube.rotation[0] * Math.PI / 180, cube.rotation[1] * Math.PI / 180, cube.rotation[2] * Math.PI / 180);
        piece.add(new THREE_.Mesh(geometry, material), edges);
        group.add(piece);
    });

    bones.forEach((child, childIndex) => {
        if (child.parent === index)
            group.add(buildBone(bones, childIndex, bone.pivot, path));
    });

    return group;
}

function ensureTemplates(): Map<string, any> {
    if (templates)
        return templates;

    templates = new Map();
    materials = [];

    for (const name of ['singleBed', 'doubleBedL', 'doubleBedR']) {
        const index = BED_BONES.findIndex(bone => bone.name === name);

        if (index >= 0)
            templates.set(name, buildBone(BED_BONES, index, [0, 0, 0], ''));
    }

    return templates;
}

function redraw(): void {
    const G = globalThis as any;

    try {
        for (const preview of G.Preview?.all ?? [])
            preview.render?.();
    }
    catch {
        // the next frame shows it
    }

    G.Canvas?.updateView?.({ elements: [], element_aspects: {} });
}

function removeBed(): void {
    if (root) {
        (globalThis as any).Canvas?.scene?.remove(root);
        root = null;
    }

    shown = '';
    redraw();
}

/** Puts the bed in the viewport as the open project's settings say, or takes it away */
export function syncBed(): void {
    const G = globalThis as any;
    const format = G.Format?.id;

    if (!G.Canvas?.scene || !G.THREE || (format !== STRUT_MODEL_ID && format !== STRUT_WORKSPACE_ID) || !G.Project) {
        if (root)
            removeBed();

        return;
    }

    const state = currentBed();

    if (!state.on) {
        if (root)
            removeBed();

        return;
    }

    const key = JSON.stringify(state);

    if (root && key === shown && root.parent)
        return;

    const made = ensureTemplates();

    if (!root) {
        root = new G.THREE.Group();
        root.name = GROUP_NAME;
    }

    root.clear();

    for (const piece of placeBed(state)) {
        const template = made.get(piece.bone);

        if (!template)
            continue;

        const wrapper = new G.THREE.Group();

        wrapper.matrixAutoUpdate = false;
        // eslint-disable-next-line prefer-spread
        wrapper.matrix.set.apply(wrapper.matrix, piece.matrix as number[]);
        wrapper.add(template.clone(true));
        root.add(wrapper);
    }

    for (const material of materials)
        material.opacity = material.type === 'LineBasicMaterial' ? Math.min(1, state.opacity + 0.15) : state.opacity;

    for (const material of materials)
        material.depthWrite = state.opacity >= 1 || material.type === 'LineBasicMaterial' ? material.depthWrite : false;

    if (!root.parent)
        G.Canvas.scene.add(root);

    shown = key;
    redraw();
}

// ===============================================================
// The panel
// ===============================================================

let panel: any = null;
let styles: any = null;

const CSS = `
    .strut_bed { padding: 8px 10px; }
    .strut_bed label { display: flex; align-items: center; gap: 6px; margin: 6px 0; }
    .strut_bed .strut_bed_row { display: flex; align-items: center; gap: 8px; margin: 6px 0; }
    .strut_bed .strut_bed_row > span:first-child { min-width: 82px; color: var(--color-subtle_text); }
    .strut_bed select, .strut_bed input[type=number] { flex: 1; min-width: 0; }
    .strut_bed .strut_bed_note { margin: 8px 0 0 0; padding: 6px 8px; border-left: 3px solid var(--color-accent, #3a7bd5); background: var(--color-back); color: var(--color-subtle_text); font-size: 0.88em; line-height: 1.35; }
    .strut_bed .strut_bed_head { font-weight: bold; margin-bottom: 4px; }
    .strut_bed .strut_bed_seg { display: flex; border: 1px solid var(--color-border); border-radius: 3px; overflow: hidden; flex: 1; }
    .strut_bed .strut_bed_seg span { flex: 1; text-align: center; padding: 3px 6px; cursor: pointer; background: var(--color-button); }
    .strut_bed .strut_bed_seg span.on { background: var(--color-accent, #3a7bd5); color: var(--color-light, #fff); }
`;

function noteFor(state: BedState, inScene: boolean): string {
    if (state.use === 'scene') {
        return `The bed is where the game puts it for a scene on a bed: the middle of its foot block ${(1 - state.offset).toFixed(2)} blocks in front of the character's origin`
            + (state.kind === 'double' ? ', and the scene is on the line between the two beds' : '')
            + `. ${inScene ? 'The offset is this scene\'s bed_alignment_offset, saved with the scene.' : 'In a scene this is the scene\'s bed_alignment_offset: set it in the scene\'s settings in the Pack Creator.'}`;
    }

    if (state.sleeper === 'mob')
        return `A settler or wild girl is slid back ${mobSlide(state.height).toFixed(2)} blocks along the bed and laid on her back by the game, so her clip is made standing: the bed is drawn behind her back, with its head end up. A morphed player is not laid down by the game.`;

    return 'A morphed player is only turned to the bed: her clip has to lie her down itself. The bed is drawn where it is when she is put in its head block, 0.6875 blocks above its bottom.';
}

function createPanel(): void {
    const Panel_ = (globalThis as any).Panel;

    if (!Panel_ || panel)
        return;

    styles = (Blockbench as any).addCSS(CSS);
    panel = new Panel_('strut_bed', {
        name: 'Bed',
        icon: 'single_bed',
        growable: true,
        resizable: true,
        condition: { formats: [STRUT_MODEL_ID, STRUT_WORKSPACE_ID], modes: ['edit', 'animate'] },
        default_position: { slot: 'right_bar', float_position: [0, 0], float_size: [300, 380], height: 380 },
        component: {
            data() {
                return { s: currentBed(), inScene: sceneSettings() !== null };
            },
            created(this: any) {
                // the project can change under the panel: another project, or the scene's settings
                this.timer = setInterval(() => this.pull(), 600);
            },
            beforeDestroy(this: any) {
                clearInterval(this.timer);
            },
            watch: {
                s: {
                    deep: true,
                    handler(this: any) {
                        this.push();
                    },
                },
            },
            computed: {
                note(this: any): string {
                    return noteFor(this.s, this.inScene);
                },
            },
            methods: {
                pull(this: any) {
                    const next = currentBed();

                    this.inScene = sceneSettings() !== null;

                    if (JSON.stringify(next) !== JSON.stringify(this.s))
                        this.s = next;
                },
                push(this: any) {
                    const state: BedState = { ...this.s, offset: number(Number(this.s.offset), 0), height: clamp(number(Number(this.s.height), 1.8), 0.3, 4), opacity: clamp(number(Number(this.s.opacity), 0.6), 0.15, 1) };

                    if (JSON.stringify(state) === JSON.stringify(currentBed()))
                        return;

                    save(state);
                    syncBed();
                },
                set(this: any, key: string, value: unknown) {
                    this.s = { ...this.s, [key]: value };
                },
            },
            template: `
                <div class="strut_bed">
                    <label><input type="checkbox" :checked="s.on" @change="set('on', $event.target.checked)"> <span class="strut_bed_head">Show the game's bed</span></label>
                    <template v-if="s.on">
                        <div class="strut_bed_row"><span>For</span>
                            <div class="strut_bed_seg">
                                <span :class="{on: s.use === 'scene'}" @click="set('use', 'scene')">A scene on a bed</span>
                                <span :class="{on: s.use === 'sleep'}" @click="set('use', 'sleep')">Sleeping</span>
                            </div>
                        </div>
                        <div class="strut_bed_row"><span>Bed</span>
                            <div class="strut_bed_seg">
                                <span :class="{on: s.kind === 'single'}" @click="set('kind', 'single')">Single</span>
                                <span :class="{on: s.kind === 'double'}" @click="set('kind', 'double')">Double</span>
                            </div>
                        </div>
                        <div class="strut_bed_row" v-if="s.use === 'scene'"><span>Bed offset</span><input type="number" step="0.05" :value="s.offset" @change="set('offset', Number($event.target.value))"><span>blocks</span></div>
                        <template v-if="s.use === 'sleep'">
                            <div class="strut_bed_row"><span>Who sleeps</span>
                                <select :value="s.sleeper" @change="set('sleeper', $event.target.value)">
                                    <option value="mob">A settler or wild girl</option>
                                    <option value="player">A morphed player</option>
                                </select>
                            </div>
                            <div class="strut_bed_row" v-if="s.sleeper === 'mob'"><span>Her height</span><input type="number" step="0.05" min="0.3" max="4" :value="s.height" @change="set('height', Number($event.target.value))"><span>blocks</span></div>
                            <div class="strut_bed_row" v-if="s.kind === 'double'"><span>Lies in</span>
                                <div class="strut_bed_seg">
                                    <span :class="{on: s.side === 'left'}" @click="set('side', 'left')">The left half</span>
                                    <span :class="{on: s.side === 'right'}" @click="set('side', 'right')">The right half</span>
                                </div>
                            </div>
                        </template>
                        <div class="strut_bed_row"><span>Opacity</span><input type="range" min="0.15" max="1" step="0.05" :value="s.opacity" @input="set('opacity', Number($event.target.value))"></div>
                        <div class="strut_bed_note">{{ note }}</div>
                    </template>
                    <div class="strut_bed_note" v-else>Shows the game's own bed in the viewport, where the game puts it, to make a scene on a bed or a sleeping clip against. It is only a reference: it is not part of the model and is not exported.</div>
                </div>`,
        },
    });
}

function deletePanel(): void {
    panel?.delete?.();
    panel = null;
    styles?.delete?.();
    styles = null;
}

// ===============================================================
// Loading
// ===============================================================

const onProject = (): void => syncBed();

export function loadBedReference(): void {
    Blockbench.on('select_project', onProject);
    Blockbench.on('load_project', onProject);
    Blockbench.on('unselect_project', removeBed);
    createPanel();
    timer = setInterval(syncBed, 600);
}

export function unloadBedReference(): void {
    Blockbench.removeListener('select_project', onProject);
    Blockbench.removeListener('load_project', onProject);
    Blockbench.removeListener('unselect_project', removeBed);

    if (timer)
        clearInterval(timer);

    timer = null;
    removeBed();
    deletePanel();
}

/** The action for the View menu: shows or hides the bed in the open project */
export function createBedMenuItems(): { action: Action; menuCategory: string }[] {
    return [{
        action: new (Action as any)('strut_toggle_bed', {
            name: 'Strut: Show or Hide the Game\'s Bed',
            icon: 'single_bed',
            description: 'Shows the game\'s bed in the viewport, where the game puts it for a scene on a bed or a sleeping clip, as a reference. Set what it is for in the Bed panel',
            category: 'view',
            condition: () => (globalThis as any).Format?.id === STRUT_MODEL_ID || (globalThis as any).Format?.id === STRUT_WORKSPACE_ID,
            click() {
                const state = currentBed();

                save({ ...state, on: !state.on });
                syncBed();
            },
        }),
        menuCategory: 'view',
    }];
}
