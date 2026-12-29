/**
 * 全局无障碍补丁：集中处理 Element Plus 内部组件缺失的可访问名称，
 * 避免每个页面的分页组件都要单独传参。
 */

const PAGER_SIZE_LABEL = '每页条数'

/** 给分页「每页条数」下拉补 aria-label（Element Plus 未暴露对应属性） */
function labelPagerSizes() {
  document.querySelectorAll('.el-pagination__sizes .el-select__input').forEach((input) => {
    if (!input.getAttribute('aria-label')) input.setAttribute('aria-label', PAGER_SIZE_LABEL)
  })
}

/**
 * 分页通常随列表数据异步渲染，这里监听 DOM 变化并在下一帧统一补标签；
 * 同一帧内的多次变更只处理一次，避免图表等高频更新时的额外开销。
 */
export function installPagerA11y() {
  labelPagerSizes()
  let scheduled = false
  const observer = new MutationObserver(() => {
    if (scheduled) return
    scheduled = true
    requestAnimationFrame(() => {
      scheduled = false
      labelPagerSizes()
    })
  })
  observer.observe(document.body, { childList: true, subtree: true })
}
