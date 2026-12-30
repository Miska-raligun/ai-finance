// 保留现有主题名，供各图表通过 charts.js 统一注册。
export const ANIMAL_ECHARTS_THEME = {
  color: [
    '#e05380', '#3388bb', '#f7cd67', '#82d5bb', '#b77dee',
    '#889df0', '#e59266', '#8ac68a', '#fc736d', '#d1da49',
  ],
  backgroundColor: 'transparent',
  textStyle: {
    fontFamily: "'Nunito', 'Noto Sans SC', sans-serif",
    color: '#292a43',
  },
  title: {
    textStyle: { color: '#171931', fontWeight: 700, fontFamily: "'Nunito', 'Noto Sans SC', sans-serif" },
    subtextStyle: { color: '#627483' },
  },
  legend: {
    textStyle: { color: '#292a43', fontFamily: "'Nunito', 'Noto Sans SC', sans-serif" },
    itemGap: 14,
  },
  tooltip: {
    backgroundColor: 'rgba(247, 243, 223, 0.98)',
    borderColor: '#c8d6dc',
    borderWidth: 1.5,
    padding: [10, 14],
    textStyle: { color: '#292a43', fontWeight: 600, fontFamily: "'Nunito', 'Noto Sans SC', sans-serif" },
    extraCssText: 'border-radius: 14px; box-shadow: 0 4px 12px rgba(107,92,67,0.18);',
  },
  // 直角坐标轴
  categoryAxis: {
    axisLine: { lineStyle: { color: '#c8d6dc' } },
    axisTick: { lineStyle: { color: '#c8d6dc' } },
    axisLabel: { color: '#292a43', fontWeight: 600 },
    splitLine: { lineStyle: { color: '#dfe8eb', type: 'dashed' } },
    splitArea: { areaStyle: { color: ['transparent', 'rgba(237,243,244,0.4)'] } },
  },
  valueAxis: {
    axisLine: { show: false },
    axisTick: { show: false },
    axisLabel: { color: '#627483', fontWeight: 600 },
    splitLine: { lineStyle: { color: '#dfe8eb', type: 'dashed' } },
    splitArea: { show: false },
  },
  // 系列默认 — 让线条柔和（适配儿童漫画风）
  line: {
    itemStyle: { borderWidth: 2 },
    lineStyle: { width: 3 },
    symbolSize: 7,
    symbol: 'circle',
    smooth: true,
  },
  bar: {
    itemStyle: {
      barBorderRadius: [8, 8, 0, 0],
      borderColor: 'rgba(0,0,0,0.06)',
    },
  },
  pie: {
    itemStyle: { borderWidth: 2, borderColor: 'rgba(237,243,244,0.85)' },
  },
  // 缩放手柄 / 工具栏配色
  dataZoom: {
    backgroundColor: 'rgba(237,243,244,0.3)',
    fillerColor: 'rgba(25,200,185,0.15)',
    borderColor: '#c8d6dc',
    handleStyle: { color: '#e05380' },
    textStyle: { color: '#292a43' },
  },
  toolbox: {
    iconStyle: { borderColor: '#627483' },
    emphasis: { iconStyle: { borderColor: '#c12b5a' } },
  },
}
