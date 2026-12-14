export default function Head() {
  return (
    <>
      <link
        rel="preconnect"
        href="https://api.rthfi.com"
        crossOrigin="anonymous"
      />
      <link rel="dns-prefetch" href="https://api.rthfi.com" />
      <link
        rel="preconnect"
        href="https://a.basemaps.cartocdn.com"
        crossOrigin="anonymous"
      />
      <link
        rel="preconnect"
        href="https://b.basemaps.cartocdn.com"
        crossOrigin="anonymous"
      />
      <link rel="dns-prefetch" href="https://server.arcgisonline.com" />
    </>
  );
}
