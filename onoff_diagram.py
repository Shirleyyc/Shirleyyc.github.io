import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np

# 设置中文字体
plt.rcParams['font.sans-serif'] = ['DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False

fig, axes = plt.subplots(2, 2, figsize=(14, 10))

# ========== 图1: 状态转换图 ==========
ax1 = axes[0, 0]
ax1.set_xlim(0, 10)
ax1.set_ylim(0, 10)
ax1.axis('off')
ax1.set_title('On-Off Traffic State Transition Diagram', fontsize=14, fontweight='bold')

# 绘制状态圆圈
circle_off = plt.Circle((2.5, 5), 1.2, color='lightblue', ec='blue', linewidth=2)
circle_on = plt.Circle((7.5, 5), 1.2, color='lightcoral', ec='red', linewidth=2)
ax1.add_patch(circle_off)
ax1.add_patch(circle_on)

# 状态标签
ax1.text(2.5, 5, 'OFF\n(Idle)', ha='center', va='center', fontsize=12, fontweight='bold')
ax1.text(7.5, 5, 'ON\n(Burst)', ha='center', va='center', fontsize=12, fontweight='bold')

# 绘制箭头 - OFF -> ON (alpha)
ax1.annotate('', xy=(6.2, 5.5), xytext=(3.8, 5.5),
            arrowprops=dict(arrowstyle='->', color='green', lw=2))
ax1.text(5, 6.2, r'$\alpha$ (alpha)', ha='center', fontsize=11, color='green', fontweight='bold')
ax1.text(5, 5.7, 'Enter Burst', ha='center', fontsize=9, color='green')

# 绘制箭头 - ON -> OFF (beta)
ax1.annotate('', xy=(3.8, 4.5), xytext=(6.2, 4.5),
            arrowprops=dict(arrowstyle='->', color='purple', lw=2))
ax1.text(5, 3.5, r'$\beta$ (beta)', ha='center', fontsize=11, color='purple', fontweight='bold')
ax1.text(5, 3.9, 'Leave Burst', ha='center', fontsize=9, color='purple')

# 添加说明框
ax1.text(5, 1.5, 'α: Probability of transitioning from OFF to ON\nβ: Probability of transitioning from ON to OFF',
         ha='center', fontsize=10, bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.5))

# ========== 图2: 时间序列示例 ==========
ax2 = axes[0, 1]
ax2.set_title('On-Off Traffic Pattern Over Time', fontsize=14, fontweight='bold')

# 生成示例数据
np.random.seed(42)
time_steps = 100
alpha, beta, r1 = 0.1, 0.3, 0.8

state = 0  # 0 = OFF, 1 = ON
states = []
packets = []

for t in range(time_steps):
    states.append(state)
    if state == 1 and np.random.random() < r1:
        packets.append(1)
    else:
        packets.append(0)
    
    # 状态转换
    if state == 0:
        if np.random.random() < alpha:
            state = 1
    else:
        if np.random.random() < beta:
            state = 0

# 绘制状态
ax2.fill_between(range(time_steps), 0, states, alpha=0.3, color='red', label='ON State')
ax2.plot(range(time_steps), states, 'r-', linewidth=2, drawstyle='steps-post')

# 绘制数据包生成
packet_times = [t for t, p in enumerate(packets) if p == 1]
ax2.scatter(packet_times, [1.1]*len(packet_times), marker='|', s=100, color='blue', label='Packet Generated')

ax2.set_xlabel('Time Step')
ax2.set_ylabel('State (0=OFF, 1=ON)')
ax2.set_ylim(-0.2, 1.3)
ax2.legend(loc='upper right')
ax2.grid(True, alpha=0.3)

# ========== 图3: 参数影响对比 ==========
ax3 = axes[1, 0]
ax3.set_title('Effect of α and β on Burst Duration', fontsize=14, fontweight='bold')

# 不同参数组合
configs = [
    (0.05, 0.5, 'α=0.05, β=0.5\n(Long bursts)'),
    (0.2, 0.2, 'α=0.2, β=0.2\n(Balanced)'),
    (0.5, 0.05, 'α=0.5, β=0.05\n(Frequent long bursts)'),
]

colors = ['blue', 'green', 'orange']
for idx, (a, b, label) in enumerate(configs):
    # 计算平均突发长度和空闲长度
    avg_on = 1 / b if b > 0 else 0
    avg_off = 1 / a if a > 0 else 0
    
    x_pos = idx * 3
    ax3.bar(x_pos, avg_off, color='lightblue', edgecolor='blue', width=0.8, label='Avg OFF duration' if idx == 0 else '')
    ax3.bar(x_pos + 1, avg_on, color='lightcoral', edgecolor='red', width=0.8, label='Avg ON duration' if idx == 0 else '')
    ax3.text(x_pos + 0.5, max(avg_on, avg_off) + 1, label, ha='center', fontsize=9)

ax3.set_ylabel('Average Duration (time steps)')
ax3.set_xticks([])
ax3.legend()
ax3.grid(True, alpha=0.3, axis='y')

# ========== 图4: 流量强度说明 ==========
ax4 = axes[1, 1]
ax4.set_title('Packet Generation in ON State', fontsize=14, fontweight='bold')

# 显示ON状态下的包生成
on_duration = 20
r1_values = [0.3, 0.6, 0.9]

for idx, r in enumerate(r1_values):
    y_offset = idx * 0.3
    ax4.fill_between(range(on_duration), y_offset, y_offset + 0.15, alpha=0.3, color='red')
    
    # 随机生成包
    np.random.seed(idx)
    packets = [t for t in range(on_duration) if np.random.random() < r]
    ax4.scatter(packets, [y_offset + 0.075]*len(packets), marker='s', s=30, color='darkred')
    ax4.text(on_duration + 2, y_offset + 0.075, f'r₁ = {r}', va='center', fontsize=10)

ax4.set_xlabel('Time (during ON state)')
ax4.set_ylim(-0.1, 1.0)
ax4.set_xlim(-2, 30)
ax4.set_yticks([])
ax4.set_title('Packet Generation in ON State (r₁ = packet generation probability)', fontsize=12)
ax4.grid(True, alpha=0.3, axis='x')

plt.tight_layout()
plt.savefig('/home/shirley/workspace/simulator/booksim2/onoff_traffic_diagram.png', dpi=150, bbox_inches='tight')
print("Diagram saved to: onoff_traffic_diagram.png")
