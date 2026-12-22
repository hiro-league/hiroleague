// The gallery's tabs, for the gallery itself and for a menu that lists them (the core admin's).
export const GALLERY_TABS = [
	{ id: 'pieces', label: 'Pieces' },
	{ id: 'theme', label: 'Theme' },
	{ id: 'pages', label: 'Standard pages' }
] as const;

export type GalleryTab = (typeof GALLERY_TABS)[number]['id'];
