/** 저장소별 Vite·PostCSS 플러그인과 환경 파일을 로드하지 않는 고정 정적 프로필 */
export default {
    base: './',
    envDir: false,
    publicDir: false,
    css: { postcss: { plugins: [] } },
    build: { sourcemap: false, reportCompressedSize: false, assetsInlineLimit: 0 },
}
