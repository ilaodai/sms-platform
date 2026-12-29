<script setup>
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import http from '../api'

const router = useRouter()
const formRef = ref()
const loading = ref(false)
const form = reactive({
  company_name: '',
  industry: '',
  contact_name: '',
  contact_phone: '',
  email: '',
  username: '',
  password: '',
  confirm: ''
})

const industries = ['零售电商', '教育培训', '餐饮连锁', '美业门店', '地产中介', '汽车服务', '金融保险', '其他']

const rules = {
  company_name: [{ required: true, message: '请输入企业名称', trigger: 'blur' }],
  contact_name: [{ required: true, message: '请输入联系人姓名', trigger: 'blur' }],
  contact_phone: [
    { required: true, message: '请输入联系电话', trigger: 'blur' },
    { pattern: /^1[3-9]\d{9}$/, message: '手机号格式不正确', trigger: 'blur' }
  ],
  username: [
    { required: true, message: '请设置登录账号', trigger: 'blur' },
    { min: 3, max: 20, message: '账号长度为 3-20 位', trigger: 'blur' }
  ],
  password: [
    { required: true, message: '请设置登录密码', trigger: 'blur' },
    {
      validator: (rule, value, callback) => {
        if (!value || value.length < 8) return callback(new Error('密码至少 8 位'))
        if (!/[a-zA-Z]/.test(value) || !/\d/.test(value)) return callback(new Error('密码需同时包含字母和数字'))
        callback()
      },
      trigger: 'blur'
    }
  ],
  confirm: [
    {
      validator: (rule, value, callback) => {
        if (value !== form.password) callback(new Error('两次输入的密码不一致'))
        else callback()
      },
      trigger: 'blur'
    }
  ]
}

async function submit() {
  await formRef.value.validate()
  loading.value = true
  try {
    const payload = { ...form }
    delete payload.confirm
    await http.post('/auth/register', payload)
    ElMessage.success('入驻申请已提交，平台审核通过后即可登录')
    router.push('/login')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <!-- 注册页独立于控制台布局，这里显式声明主内容地标，读屏用户可直接跳到表单 -->
  <div class="auth-page" role="main">
    <section class="auth-visual">
      <div class="auth-brand">
        <div class="brand-mark">云</div>
        <span>企业入驻申请</span>
      </div>
      <div class="auth-hero">
        <h1>开通企业短信账户<br /><span>最快当天完成审核</span></h1>
        <p>
          提交企业资料后，平台运营将完成实名与签名资质审核。审核通过即可导入会员、创建群发任务，
          所有短信内容均经过敏感词与人工双重校验。
        </p>
        <div class="auth-metrics">
          <div><b>0 元</b><span>开户费用</span></div>
          <div><b>0.05 元</b><span>起 / 条</span></div>
          <div><b>1 天</b><span>审核时效</span></div>
        </div>
        <div class="auth-points">
          <div><el-icon><Select /></el-icon>企业间数据完全隔离，会员资料独立存储</div>
          <div><el-icon><Select /></el-icon>支持 CS V / Excel 批量导入会员资料</div>
          <div><el-icon><Select /></el-icon>充值即用，按成功发送条数计费</div>
        </div>
      </div>
    </section>

    <section class="auth-form-side">
      <div class="auth-form" style="max-width: 420px">
        <h2>企业入驻</h2>
        <div class="sub">填写企业信息，审核通过后短信功能自动开通</div>
        <el-form ref="formRef" :model="form" :rules="rules" label-position="top">
          <el-form-item label="企业名称" prop="company_name">
            <el-input v-model="form.company_name" placeholder="请填写营业执照上的企业全称" />
          </el-form-item>
          <el-form-item label="所属行业">
            <el-select v-model="form.industry" placeholder="请选择行业" style="width: 100%">
              <el-option v-for="item in industries" :key="item" :label="item" :value="item" />
            </el-select>
          </el-form-item>
          <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px">
            <el-form-item label="联系人" prop="contact_name">
              <el-input v-model="form.contact_name" placeholder="姓名" />
            </el-form-item>
            <el-form-item label="手机号" prop="contact_phone">
              <el-input v-model="form.contact_phone" placeholder="11 位手机号" />
            </el-form-item>
          </div>
          <el-form-item label="登录账号" prop="username">
            <el-input v-model="form.username" placeholder="3-20 位字母或数字" />
          </el-form-item>
          <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px">
            <el-form-item label="登录密码" prop="password">
              <el-input v-model="form.password" type="password" show-password placeholder="至少 8 位，含字母和数字" />
            </el-form-item>
            <el-form-item label="确认密码" prop="confirm">
              <el-input v-model="form.confirm" type="password" show-password placeholder="再次输入" />
            </el-form-item>
          </div>
          <el-button type="primary" :loading="loading" style="width: 100%; height: 42px" @click="submit">
            提交入驻申请
          </el-button>
        </el-form>
        <div class="auth-links">
          <span>已有账号？<router-link to="/login" class="link">返回登录</router-link></span>
        </div>
      </div>
    </section>
  </div>
</template>
