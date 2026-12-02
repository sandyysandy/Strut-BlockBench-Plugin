/**
 * Whether an element or bone is shown in the editor: neither it nor a bone or character above it has been hidden with the eye. Hiding only takes a thing out of sight; it is
 * still part of the model, so it is still simulated and still a body (only what is drawn follows this)
 */
export function shownInEditor(node: any): boolean {
    for (let n = node; n && typeof n === 'object'; n = n.parent) {
        if (n.visibility === false) return false;
    }

    return true;
}
