/** Published satellite (InSAR) measurements for an area. Not node readings. */
export interface SiteReference {
  text: string;
  url: string;
}

const RANIGANJ_STUDY = 'https://www.tandfonline.com/doi/full/10.1080/19475705.2024.2375546';

export const SITE_REFERENCES: Record<string, SiteReference> = {
  Raniganj: {
    text: 'Published subsidence up to 21 mm/yr (2017–2023)',
    url: RANIGANJ_STUDY,
  },
  Jharia: {
    text: 'Published subsidence up to 29 mm/yr (2007–2010)',
    url: RANIGANJ_STUDY,
  },
};
