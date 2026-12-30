import './style.css';
export const metadata = {title:'QueryMind | ERP Analytics',description:'Conversational ERP analytics workspace'};
export default function Layout({children}) {
  return (
    <html lang="en">
      <body suppressHydrationWarning>{children}</body>
    </html>
  );
}
