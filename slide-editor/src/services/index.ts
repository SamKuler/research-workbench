import message from '@/utils/message'

export default {
  async getMockData<T>(filename: string): Promise<T> {
    try {
      const response = await fetch(`${import.meta.env.BASE_URL}mocks/${filename}.json`)
      if (!response.ok) throw new Error('读取模板失败')
      return await response.json() as T
    }
    catch (error) {
      message.error('读取本地模板失败')
      throw error
    }
  },
}
