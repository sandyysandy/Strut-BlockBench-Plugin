/* eslint-disable @typescript-eslint/no-explicit-any */

/**
 * The plugin's own icons. Blockbench draws an {@code icon-name} as an element of that class, so an icon of ours is a class with a mask: it takes the colour of the text
 * around it (the theme's, the accent when a button is on, white on a hovered button) and scales with the font size, as the built-in ones do
 */

/**
 * Physics: a weight hanging on a spring, with the arcs it swings through. It says "something moves under its own weight", which the generic wave it replaces did not
 * (that one is the water of the game's own fluids)
 */
export const PHYSICS_ICON = 'icon-strut_physics';

const SVG: Record<string, string> = {
    [PHYSICS_ICON]: [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">',
        // the ceiling it hangs from
        '<path d="M6 2.2h12" stroke="#000" stroke-width="1.9" stroke-linecap="round" fill="none"/>',
        // the spring
        '<path d="M12 2.8v1.9l-4.6 1.7 9.2 2.9-9.2 2.9 9.2 2.9-4.6 1.7v1" stroke="#000" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
        // the weight
        '<circle cx="12" cy="19.6" r="3.4" fill="#000"/>',
        // the swing, to either side of it
        '<path d="M5.6 16.6a5.4 5.4 0 0 0 0 6M18.4 16.6a5.4 5.4 0 0 1 0 6" stroke="#000" stroke-width="1.6" stroke-linecap="round" fill="none"/>',
        '</svg>',
    ].join(''),
};

let styles: any = null;

/** The CSS that gives each icon its shape; the data URL is the mask */
export function iconCss(): string {
    return Object.entries(SVG).map(([name, svg]) => `
        .${name} { display: inline-block; width: 1em; height: 1em; vertical-align: middle; background-color: currentColor;
            -webkit-mask: url("data:image/svg+xml,${encodeURIComponent(svg)}") center / contain no-repeat; mask: url("data:image/svg+xml,${encodeURIComponent(svg)}") center / contain no-repeat; }
        i.${name}:before, i.${name}:after { content: none; }
    `).join('\n');
}

export function loadIcons(): void {
    if (!styles)
        styles = (globalThis as any).Blockbench?.addCSS(iconCss());
}

export function unloadIcons(): void {
    styles?.delete?.();
    styles = null;
}
