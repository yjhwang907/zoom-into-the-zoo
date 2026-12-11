"""UX/UI 추가 회귀 테스트. pygame-ce가 설치된 개발 PC에서 실행."""
import pygame
from driver import make_app, data, BASE
from animal20q.ui import UI
import os
pygame.init()


def test_primary_layout_and_unknown_mapping():
    for size in [(1024,600),(1280,768),(1280,720)]:
        ui=UI(pygame.Surface(size),os.path.join(BASE,'assets'))
        for view in [dict(screen='start',lines='안녕!',question='게임 할래?',options=['좋아!'],content=('think','?')),
                     dict(screen='q',lines='좋아!',question='그 동물은 몸에 어떤 무늬가 있었어?',options=['줄무늬','점무늬','무늬 없이 한 가지 색','얼룩덜룩한 무늬'],unknown=True,content=('qno',3,10))]:
            ui.draw(view)
            d=ui.layout_debug
            assert d['header_text_fits']
            assert all(not d['header'].colliderect(r) for r in d['buttons'])
            assert all(ui.screen.get_rect().contains(r) for r in d['buttons'])
            if view.get('unknown'):
                assert [i for _,i in ui.option_rects]==[0,1,2,3,4]
                assert len({r.size for r,_ in ui.option_rects})==1


def test_all_representative_images():
    ui=UI(pygame.Surface((1024,600)),os.path.join(BASE,'assets'))
    for g in data().groups:
        assert ui.animal_image(g.name) is not None


def test_game_bonus_can_skip_without_losing_reward():
    app=make_app(['--mode','game'])
    g=next(g for g in app.E.G if len(g.species)>1)
    app.offer_stage2(g.idx,True)
    assert app.ctx[0]=='bonus_offer'
    app.press(1)
    assert app.ctx[0]=='fact' and app.sess['truth']==g.name
    assert app.sess['stage2'] is None


def test_photo_skip_preserves_end_screen():
    app=make_app()
    app.S.photo=True
    g=app.E.G[0]
    app.photo_step(g.idx)
    assert app.ctx[0]=='photo_ready'
    app.press(1)
    assert app.ctx[0]=='finale' and not app.S.photo and not app.photos
    assert not app.ctx[2]


def test_feedback_round2():
    """12/7 피드백: 첫 화면 문구·보너스 버튼·사실 카드·뒤로가기 안내·마지막 컷 화면."""
    app = make_app()
    assert '맞힐 수 있어' in app.view['question']
    g = next(g for g in app.E.G if len(g.species) > 1)
    app.offer_stage2(g.idx, True)
    assert app.view['options'] == ['응, 좋아!', '안 할래']
    app.press(1)
    assert app.view['content'][0] == 'factcard' and app.view['content'][1] is g
    assert app.sess.get('back_hint') or not app.view.get('can_back')
    for name in ('yes', 'no', 'unknown', 'feather', 'shell', 'skin', 'pose_v'):
        assert app.ui.emoji(name, 40) is not None


def test_last_shot_keeps_finished_fourcut():
    app = make_app(['--virtual-kid', '126'])
    app.S.photo = True
    g = app.E.G[0]
    app.photo_step(g.idx)
    app.press(0)
    seen_blank = False
    for _ in range(400):
        app.advance(60)
        if app.ctx and app.ctx[0] == 'finale':
            break
        if app.phase == 'ready' and app.mirror_frame is None:
            seen_blank = True
    assert app.ctx[0] == 'finale' and not seen_blank


def test_hw_back_button_goes_back():
    app = make_app()
    app.press(0)                                   # 시작 → 다음 화면
    for _ in range(80):
        app.advance(60)
        if app.view.get('can_back'):
            break
    before = app.ctx
    class FakeBtns:
        def __init__(self): self.q = [('back', None)]
        def poll(self):
            q, self.q = self.q, []
            return q
        def set_leds(self, *a): pass
        def set_gauge(self, *a): pass
        def effect(self, *a, **k): pass
    app.buttons = FakeBtns()
    app.now += 1000
    app.poll_hw()
    assert app.ctx != before
