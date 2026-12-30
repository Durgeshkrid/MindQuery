'use client';
import TenantWorkspace from '../tenant-workspace';

const paths={
  chat:'M21 11.5a8.5 8.5 0 0 1-8.5 8.5H5l1.5-3A8.5 8.5 0 1 1 21 11.5Z',
  grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  database:'M20 5c0 2-3.6 3.5-8 3.5S4 7 4 5s3.6-3.5 8-3.5 8 1.5 8 3.5z M4 5v14c0 2 3.6 3.5 8 3.5s8-1.5 8-3.5V5 M4 12c0 2 3.6 3.5 8 3.5s8-1.5 8-3.5',
  book:'M4 4h15v16H4z M8 8h8 M8 12h8 M8 16h5',
  log:'M5 3h14v18H5z M8 8h8 M8 12h8 M8 16h5',
  sliders:'M4 6h16 M4 12h16 M4 18h16 M8 3v6 M15 9v6 M10 15v6',
  cpu:'M6 6h12v12H6z M9 9h6v6H9z M9 2v4 M15 2v4 M9 18v4 M15 18v4 M2 9h4 M2 15h4 M18 9h4 M18 15h4',
  spark:'M12 2l2.4 7.6L22 12l-7.6 2.4L12 22l-2.4-7.6L2 12l7.6-2.4z'
};
function Icon({name,size=20}){
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]||paths.grid}/></svg>;
}
export default function WorkspaceView({initialTab='chat'}){return <TenantWorkspace Icon={Icon} initialTab={initialTab}/>}

