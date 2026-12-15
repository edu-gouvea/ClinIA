import { Plus } from 'lucide-react';

/** Marca ClinIA: "Clin" em azul-marinho, "IA" em verde-água e uma cruz no lugar do pingo do "i". */
export function BrandLogo() {
  return <>
    <span className="brand-mark" aria-hidden="true"><Plus size={16} strokeWidth={3} /></span>
    <span className="brand-wordmark" aria-hidden="true">
      <span className="brand-clin">Cl<span className="brand-i">ı</span>n</span><span className="brand-ia">IA</span>
    </span>
  </>;
}
