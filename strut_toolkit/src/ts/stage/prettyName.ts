/**
 * A name for people from the name of an actor's group: the {@code @} left off, words split at underscores, dashes, dots and where a lower case letter meets a capital,
 * and each word started with a capital ({@code @snow_fox} and {@code @SnowFox} are both {@code Snow Fox}). Capitals already there are kept ({@code NPC} stays)
 */
export function prettyName(label: string): string {
    const words = label
        .replace(/^@+/, '')
        .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
        .split(/[\s_\-./]+/)
        .filter(word => word !== '');

    return words.map(word => word.charAt(0).toUpperCase() + word.slice(1)).join(' ');
}
