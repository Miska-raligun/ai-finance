import { registerTheme } from 'echarts/core'
import VChart from 'vue-echarts'
import { ANIMAL_ECHARTS_THEME } from './echarts-theme'

// 仅在第一个图表组件加载时注册，所有实例共享。
registerTheme('animal', ANIMAL_ECHARTS_THEME)
export default VChart
