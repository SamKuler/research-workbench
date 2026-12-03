<template>
  <div class="media-input">
    <Tabs 
      :tabs="tabs" 
      v-model:value="type" 
      :tabsStyle="{ marginBottom: '15px' }" 
    />

    <template v-if="type === 'video'">
      <Input v-model:value="videoSrc" placeholder="输入工作台内的视频地址"></Input>
      <div class="btns">
        <FileInput accept="video/*" @change="files => uploadVideo(files)">
          <Button><i-icon-park-outline:upload /> 上传本地视频</Button>
        </FileInput>
        <div class="group">
          <Button @click="emit('close')" style="margin-right: 10px;">取消</Button>
          <Button type="primary" @click="insertVideo()">确认</Button>
        </div>
      </div>
    </template>

    <template v-if="type === 'audio'">
      <Input v-model:value="audioSrc" placeholder="输入工作台内的音频地址"></Input>
      <div class="btns">
        <FileInput accept="audio/*" @change="files => uploadAudio(files)">
          <Button><i-icon-park-outline:upload /> 上传本地音频</Button>
        </FileInput>
        <div class="group">
          <Button @click="emit('close')" style="margin-right: 10px;">取消</Button>
          <Button type="primary" @click="insertAudio()">确认</Button>
        </div>
      </div>
    </template>
  </div>
</template>

<script lang="ts" setup>
import { ref } from 'vue'
import message from '@/utils/message'
import { readFileDataURL } from '@/utils/file'
import { MIME_MAP } from '@/configs/mime'
import Tabs from '@/components/Tabs.vue'
import Input from '@/components/Input.vue'
import Button from '@/components/Button.vue'
import FileInput from '@/components/FileInput.vue'

type TypeKey = 'video' | 'audio'
interface TabItem {
  key: TypeKey
  label: string
}

const emit = defineEmits<{
  (event: 'insertVideo', payload: { src: string, ext?: string }): void
  (event: 'insertAudio', payload: { src: string, ext?: string }): void
  (event: 'close'): void
}>()

const type = ref<TypeKey>('video')

const videoSrc = ref('')
const audioSrc = ref('')

const tabs: TabItem[] = [
  { key: 'video', label: '视频' },
  { key: 'audio', label: '音频' },
]

const resolveLocalUrl = (input: string) => {
  if (!input.trim()) return null
  try {
    const url = new URL(input, location.origin)
    return url.origin === location.origin ? url.href : null
  }
  catch {
    return null
  }
}

const insertVideo = () => {
  const src = resolveLocalUrl(videoSrc.value)
  if (!src) return message.error('请输入工作台内的视频地址，或上传本地视频')
  emit('insertVideo', { src })
}

const insertAudio = () => {
  const src = resolveLocalUrl(audioSrc.value)
  if (!src) return message.error('请输入工作台内的音频地址，或上传本地音频')
  emit('insertAudio', { src })
}

const uploadVideo = async (files: FileList) => {
  const file = files[0]
  if (!file) return
  try {
    emit('insertVideo', { src: await readFileDataURL(file), ext: MIME_MAP[file.type] })
  }
  catch {
    message.error('读取视频失败')
  }
}

const uploadAudio = async (files: FileList) => {
  const file = files[0]
  if (!file) return
  try {
    emit('insertAudio', { src: await readFileDataURL(file), ext: MIME_MAP[file.type] })
  }
  catch {
    message.error('读取音频失败')
  }
}
</script>

<style lang="scss" scoped>
.media-input {
  width: 480px;
}
.btns {
  margin-top: 10px;
  display: flex;
  justify-content: space-between;
}
</style>
