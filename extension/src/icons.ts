const paths:Record<string,string>={
  play:'<path d="m8 5 11 7-11 7z"/>',pause:'<path d="M8 5v14M16 5v14"/>',stop:'<rect x="6" y="6" width="12" height="12" rx="1"/>',
  close:'<path d="m6 6 12 12M18 6 6 18"/>',minus:'<path d="M5 12h14"/>',expand:'<path d="M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7"/>',
  rate:'<path d="M4 19a9 9 0 1 1 16 0M12 12l5-5"/><circle cx="12" cy="12" r="1"/>',
  volume:'<path d="m11 5-6 4H2v6h3l6 4zM15 8a6 6 0 0 1 0 8M18 5a10 10 0 0 1 0 14"/>',
  app:'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M7 6.5h.01M10 6.5h.01"/>',
};
export const icon=(name:string)=>`<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name]||''}</svg>`;
export const logo='<svg viewBox="0 0 256 256" width="26" height="26" aria-hidden="true"><rect x="8" y="8" width="240" height="240" rx="56" fill="#17191c"/><g fill="#ff781f"><rect x="49" y="101" width="18" height="54" rx="9"/><rect x="84" y="74" width="18" height="108" rx="9"/><rect x="119" y="48" width="18" height="160" rx="9"/><rect x="154" y="84" width="18" height="88" rx="9"/><rect x="189" y="108" width="18" height="40" rx="9"/></g></svg>';
