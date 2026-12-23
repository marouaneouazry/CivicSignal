const categoryNames = new Map([
  ['POTHOLE', 'Nid-de-poule'],
  ['WASTE', 'Déchets et dépôts sauvages'],
  ['STREETLIGHT', 'Éclairage public'],
  ['UNCLASSIFIED', 'Non classé'],
  ['OTHER', 'Autre'],
]);

export function categoryName(code?: string | null, catalog: readonly {code: string; label: string}[] = []) {
  if (!code) return '—';
  return catalog.find(entry => entry.code === code)?.label ?? categoryNames.get(code) ?? code.replaceAll('_', ' ');
}
