// Dải thông báo cố định trên cùng mọi trang (kể cả màn đăng nhập).
export default function DemoBanner() {
  return (
    <div role="note" style={{
      position: 'sticky', top: 0, zIndex: 2000, boxSizing: 'border-box', width: '100%',
      padding: '8px 16px', textAlign: 'center', fontSize: 14, fontWeight: 600, lineHeight: 1.4,
      background: '#FEF3C7', color: '#78350F', borderBottom: '1px solid #F59E0B',
    }}>
      Web demo cho môn học, không phải kinh doanh
    </div>
  )
}
